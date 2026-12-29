"""Real MySQL 8.4 integration tests for Agent persistence, isolation, savepoints, and ORM schema parity."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import settings
from app.core.database import async_session_maker, engine
from app.core.schema_check import verify_schema_matches_orm
from app.main import app
from app.models.agent import AgentPendingAction, AgentTrace, MemoryCategory, PendingActionStatus, UserMemory
from app.models.chat import ChatMessage, ChatSession, MessageRole
from app.models.meal import Meal
from app.models.user import User
from app.schemas.user import UserRegister
from app.seed.course_accounts import create_account
from app.services.agent.context import compact_session_if_needed
from app.services.agent.memory import upsert_user_memory
from app.services.agent.protocol import AgentUsage
from app.services.agent.registry import agent_tool_registry
from app.services.agent.runtime import DietAgentRuntime
from app.services.ai_service import doubao_service


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("PRISM_TEST_MYSQL") != "1", reason="opt-in MySQL integration test")
async def test_mysql_orm_schema_consistency():
    try:
        report = await verify_schema_matches_orm(engine)
        assert report.ok, f"Schema drift detected: {report.errors}"
        assert report.dialect == "mysql"
        assert report.alembic_version == "20261229_mysql_03"
        assert report.orm_table_count == 17
        assert report.db_business_table_count == 17
        assert report.orm_column_count == 214
        assert report.db_column_count == 214
        assert report.orm_fk_count == 23
        assert report.db_fk_count == 23
        assert report.errors == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("PRISM_TEST_MYSQL") != "1", reason="opt-in MySQL integration test")
async def test_mysql_agent_persistence_isolation_and_savepoints(monkeypatch, caplog):
    assert settings.database_url.startswith("mysql+")
    suffix = uuid4().hex[:8]
    phones = ["137" + str((int(suffix, 16) + i) % 10**8).zfill(8) for i in range(2)]
    password = f"PrismAgent-{suffix}"
    created_phones: list[str] = []

    # Force deterministic offline/local Agent paths so HTTP tests don't depend on external LLM latency/quota
    monkeypatch.setattr(type(settings), "active_agent_api_key", property(lambda _self: ""))
    monkeypatch.setattr(doubao_service, "_build_user_context", lambda u, _c: f"User {u.id}")

    try:
        for idx, phone in enumerate(phones):
            acc = UserRegister(phone=phone, password=password, nickname=f"Agent测试{idx}")
            await create_account(acc, admin=False)
            created_phones.append(phone)
        async with async_session_maker() as db:
            user_a = (await db.execute(select(User).where(User.phone == phones[0]))).scalar_one()
            user_b = (await db.execute(select(User).where(User.phone == phones[1]))).scalar_one()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api") as client:
            async def login_headers(phone: str) -> dict[str, str]:
                resp = await client.post("auth/login", json={"phone": phone, "password": password})
                assert resp.status_code == 200, resp.text
                return {"Authorization": "Bearer " + resp.json()["tokens"]["access_token"]}

            headers_a = await login_headers(phones[0])
            headers_b = await login_headers(phones[1])

            # 1) Create chat sessions for A and B
            sess_a_resp = await client.post("chat/sessions", json={"title": "MySQL Agent集成测试"}, headers=headers_a)
            assert sess_a_resp.status_code == 201, sess_a_resp.text
            session_a_id = sess_a_resp.json()["id"]

            sess_b_resp = await client.post("chat/sessions", json={"title": "B的用户会话"}, headers=headers_b)
            assert sess_b_resp.status_code == 201
            session_b_id = sess_b_resp.json()["id"]

            # 2) Sync chat message staging HITL save_memory + trace persistence
            msg_resp = await client.post(
                f"chat/sessions/{session_a_id}/messages",
                json={"content": "记住我不吃香菜"},
                headers=headers_a,
            )
            assert msg_resp.status_code == 200, msg_resp.text
            msg_data = msg_resp.json()
            pending_action = (msg_data.get("attachments") or {}).get("pending_action")
            assert pending_action is not None
            action_id = pending_action["action_id"]

            # Memory should NOT exist yet before user confirmation
            assert (await client.get("agent/memories", headers=headers_a)).json() == []

            # Multi-user isolation: B cannot confirm/reject A's pending action
            assert (await client.post(f"agent/actions/{action_id}/confirm", headers=headers_b)).status_code == 404
            assert (await client.post(f"agent/actions/{action_id}/reject", headers=headers_b)).status_code == 404

            # A confirms HITL action -> persisted into user_memories & marked CONFIRMED
            confirm_resp = await client.post(f"agent/actions/{action_id}/confirm", headers=headers_a)
            assert confirm_resp.status_code == 200, confirm_resp.text
            assert confirm_resp.json()["status"] == "CONFIRMED"
            mem_id = confirm_resp.json()["result"]["memory_id"]

            mems_a = (await client.get("agent/memories", headers=headers_a)).json()
            assert len(mems_a) == 1 and mems_a[0]["id"] == mem_id
            assert (await client.get("agent/memories", headers=headers_b)).json() == []

            # Isolation on DELETE /agent/memories
            assert (await client.delete(f"agent/memories/{mem_id}", headers=headers_b)).status_code == 404

            # 3) Trace persistence + linking to message_id + DATETIME(6) UTC precision
            traces_a = (await client.get("agent/traces", headers=headers_a)).json()
            assert len(traces_a) >= 1
            assert (await client.get("agent/traces", headers=headers_b)).json() == []

            async with async_session_maker() as db:
                trace_row = (
                    await db.execute(select(AgentTrace).where(AgentTrace.session_id == session_a_id).order_by(AgentTrace.id.desc()))
                ).scalar_one()
                assert trace_row.message_id == msg_data["id"]
                action_row = (
                    await db.execute(select(AgentPendingAction).where(AgentPendingAction.id == action_id))
                ).scalar_one()
                assert action_row.message_id == msg_data["id"]
                assert action_row.status == PendingActionStatus.CONFIRMED
                assert action_row.resolved_at is not None
                assert action_row.resolved_at.utcoffset() == timezone.utc.utcoffset(None)

                dt_prec = await db.scalar(
                    text(
                        "SELECT DATETIME_PRECISION FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='agent_traces' AND COLUMN_NAME='created_at'"
                    )
                )
                assert dt_prec == 6

            # 4) SSE Streaming route persists assistant message, attachments, and trace cleanly on MySQL
            stream_resp = await client.post(
                f"chat/sessions/{session_a_id}/messages/stream",
                json={"content": "对比鸡蛋和咸鸭蛋"},
                headers=headers_a,
            )
            assert stream_resp.status_code == 200, stream_resp.text
            assert "event: artifact_chart" in stream_resp.text
            assert "event: done" in stream_resp.text

            # 5) Stage + confirm draft_text_intake on real MySQL (exercises fixed intake_svc.confirm path)
            async with async_session_maker.begin() as db:
                intake_stage = await agent_tool_registry.stage_write_action(
                    db,
                    user=user_a,
                    conditions=[],
                    session_id=session_a_id,
                    tool_name="draft_text_intake",
                    arguments={"text": "午餐吃了鸡胸肉150克"},
                    user_query="午餐吃了鸡胸肉150克",
                )
                assert intake_stage.get("pending_action") is not None
                intake_action_id = intake_stage["pending_action"]["action_id"]

            intake_confirm = await client.post(f"agent/actions/{intake_action_id}/confirm", headers=headers_a)
            assert intake_confirm.status_code == 200, intake_confirm.text
            assert intake_confirm.json()["status"] == "CONFIRMED"
            assert len(intake_confirm.json()["result"]["meal_ids"]) >= 1

            # Verify Meal row truly persisted in MySQL
            async with async_session_maker() as db:
                meal_count = await db.scalar(
                    select(Meal.id).where(Meal.user_id == user_a.id)
                )
                assert meal_count is not None

            # 6) Stage + reject HITL action -> status REJECTED, zero target mutation
            async with async_session_maker.begin() as db:
                reject_stage = await agent_tool_registry.stage_write_action(
                    db,
                    user=user_a,
                    conditions=[],
                    session_id=session_a_id,
                    tool_name="propose_save_memory",
                    arguments={"category": "GOAL", "memory_key": f"reject_{suffix}", "content": "不要保存"},
                    user_query="不要保存",
                )
                reject_action_id = reject_stage["pending_action"]["action_id"]

            reject_resp = await client.post(f"agent/actions/{reject_action_id}/reject", headers=headers_a)
            assert reject_resp.status_code == 200
            assert reject_resp.json()["status"] == "REJECTED"
            mems_after_reject = (await client.get("agent/memories", headers=headers_a)).json()
            assert all(m["memory_key"] != f"reject_{suffix}" for m in mems_after_reject)

            # 7) DB UniqueConstraint on (user_id, memory_key) raises IntegrityError on duplicate insert
            async with async_session_maker() as db:
                await upsert_user_memory(
                    db,
                    user_a.id,
                    category=MemoryCategory.HABIT,
                    memory_key=f"dup_{suffix}",
                    content="第一条",
                    source_session_id=session_a_id,
                )
                await db.commit()

                db.add(
                    UserMemory(
                        user_id=user_a.id,
                        category=MemoryCategory.HABIT,
                        memory_key=f"dup_{suffix}",
                        content="重复键冲突",
                    )
                )
                with pytest.raises(IntegrityError):
                    await db.flush()
                await db.rollback()

            # 8) Rolling summary persistence on chat_sessions
            async with async_session_maker.begin() as db:
                roll_sess = ChatSession(user_id=user_a.id, title="滚动摘要测试会话")
                db.add(roll_sess)
                await db.flush()
                for idx in range(10):
                    db.add(
                        ChatMessage(
                            session_id=roll_sess.id,
                            role=MessageRole.USER if idx % 2 == 0 else MessageRole.ASSISTANT,
                            content=f"第{idx + 1}条历史对话记录，包含鸡胸肉与低钠饮食分析数据",
                        )
                    )
                await db.flush()
                all_msgs = list(
                    (
                        await db.execute(
                            select(ChatMessage)
                            .where(ChatMessage.session_id == roll_sess.id)
                            .order_by(ChatMessage.id.asc())
                        )
                    ).scalars().all()
                )
                summary_text = await compact_session_if_needed(db, roll_sess, all_msgs)
                assert summary_text
                roll_sess_id = roll_sess.id
                expected_until_id = all_msgs[-7].id

            async with async_session_maker() as db:
                reloaded_sess = (await db.execute(select(ChatSession).where(ChatSession.id == roll_sess_id))).scalar_one()
                assert reloaded_sess.rolling_summary
                assert reloaded_sess.summary_until_message_id == expected_until_id

            # 9) Savepoint hygiene: trace persistence failure MUST NOT poison outer transaction!
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger="app.services.agent.runtime"):
                async with async_session_maker.begin() as db:
                    outer_sess = ChatSession(user_id=user_b.id, title="Savepoint事务存活测试")
                    db.add(outer_sess)
                    await db.flush()
                    outer_sess_id = outer_sess.id

                    failed_trace_id = await DietAgentRuntime._save_trace_safe(
                        db,
                        request_id=f"badtrace_{suffix}",
                        user_id=user_b.id,
                        session_id=999999999,  # Invalid FK triggers IntegrityError
                        model_name="test-model",
                        steps=[],
                        usage=AgentUsage(),
                        total_ms=1.0,
                        guardrail_triggered=False,
                        status="completed",
                    )
                    assert failed_trace_id is None
                # Outer transaction MUST commit cleanly
            assert any("AgentTrace" in rec.message for rec in caplog.records)
            async with async_session_maker() as db:
                assert (await db.execute(select(ChatSession).where(ChatSession.id == outer_sess_id))).scalar_one() is not None

            # 10) FK ON DELETE semantics: deleting session sets memory.source_session_id=NULL & trace.session_id=NULL, cascades pending_actions
            assert (await client.delete(f"chat/sessions/{session_a_id}", headers=headers_a)).status_code == 200
            async with async_session_maker() as db:
                mem_after_del = (await db.execute(select(UserMemory).where(UserMemory.id == mem_id))).scalar_one()
                assert mem_after_del.source_session_id is None
                trace_after_del = (
                    await db.execute(select(AgentTrace).where(AgentTrace.id == trace_row.id))
                ).scalar_one()
                assert trace_after_del.session_id is None
                gone_action = (
                    await db.execute(select(AgentPendingAction).where(AgentPendingAction.id == action_id))
                ).scalar_one_or_none()
                assert gone_action is None

            # User A still works fine for B's isolation check (delete B's session too)
            assert (await client.delete(f"chat/sessions/{session_b_id}", headers=headers_b)).status_code == 200
    finally:
        async with async_session_maker.begin() as db:
            await db.execute(delete(User).where(User.phone.in_(created_phones)))
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("PRISM_TEST_MYSQL") != "1", reason="opt-in MySQL integration test")
async def test_mysql_agent_pending_action_concurrency_and_races():
    """Verify row-level FOR UPDATE lock + atomic CAS prevent duplicate confirm or confirm/reject races."""
    assert settings.database_url.startswith("mysql+")
    suffix = uuid4().hex[:8]
    phone = "136" + str(int(suffix, 16) % 10**8).zfill(8)
    password = f"PrismRace-{suffix}"

    try:
        await create_account(UserRegister(phone=phone, password=password, nickname="并发锁测试"), admin=False)
        async with async_session_maker() as db:
            user = (await db.execute(select(User).where(User.phone == phone))).scalar_one()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api") as client:
            login = await client.post("auth/login", json={"phone": phone, "password": password})
            assert login.status_code == 200, login.text
            headers = {"Authorization": "Bearer " + login.json()["tokens"]["access_token"]}

            # 1) Five concurrent confirm requests on the same draft_text_intake action -> strictly 1 succeeds, 4 get 409, 1 meal row
            async with async_session_maker.begin() as db:
                staged_meal = await agent_tool_registry.stage_write_action(
                    db,
                    user=user,
                    conditions=[],
                    session_id=None,
                    tool_name="draft_text_intake",
                    arguments={"text": "晚餐吃了鸡胸肉120克"},
                    user_query="晚餐吃了鸡胸肉120克",
                )
                meal_action_id = staged_meal["pending_action"]["action_id"]

            confirm_responses = await asyncio.gather(
                *[client.post(f"agent/actions/{meal_action_id}/confirm", headers=headers) for _ in range(5)]
            )
            assert sorted(r.status_code for r in confirm_responses) == [200, 409, 409, 409, 409]
            assert (await client.post(f"agent/actions/{meal_action_id}/reject", headers=headers)).status_code == 409

            async with async_session_maker() as db:
                meal_cnt = await db.scalar(select(func.count()).select_from(Meal).where(Meal.user_id == user.id))
                assert meal_cnt == 1

            # 2) Concurrent confirm vs reject race across 3 rounds -> strictly [200, 409] and DB side effect matches winner status
            for round_idx in range(3):
                mem_key = f"race_{suffix}_{round_idx}"
                async with async_session_maker.begin() as db:
                    staged_mem = await agent_tool_registry.stage_write_action(
                        db,
                        user=user,
                        conditions=[],
                        session_id=None,
                        tool_name="propose_save_memory",
                        arguments={
                            "category": "DISLIKE",
                            "memory_key": mem_key,
                            "content": f"并发竞争测试忌口{round_idx}",
                        },
                        user_query=f"记住并发竞争测试忌口{round_idx}",
                    )
                    race_action_id = staged_mem["pending_action"]["action_id"]

                pair = await asyncio.gather(
                    client.post(f"agent/actions/{race_action_id}/confirm", headers=headers),
                    client.post(f"agent/actions/{race_action_id}/reject", headers=headers),
                )
                assert sorted(r.status_code for r in pair) == [200, 409]

                async with async_session_maker() as db:
                    act_row = (
                        await db.execute(select(AgentPendingAction).where(AgentPendingAction.id == race_action_id))
                    ).scalar_one()
                    mem_cnt = await db.scalar(
                        select(func.count())
                        .select_from(UserMemory)
                        .where(UserMemory.user_id == user.id, UserMemory.memory_key == mem_key)
                    )
                    if act_row.status == PendingActionStatus.CONFIRMED:
                        assert mem_cnt == 1
                    else:
                        assert act_row.status == PendingActionStatus.REJECTED
                        assert mem_cnt == 0

            # 3) Explicit reject followed by reject & confirm -> both return 409 and never write
            async with async_session_maker.begin() as db:
                staged_rej = await agent_tool_registry.stage_write_action(
                    db,
                    user=user,
                    conditions=[],
                    session_id=None,
                    tool_name="propose_save_memory",
                    arguments={"category": "GOAL", "memory_key": f"rej_only_{suffix}", "content": "已取消目标"},
                    user_query="已取消目标",
                )
                rej_action_id = staged_rej["pending_action"]["action_id"]

            assert (await client.post(f"agent/actions/{rej_action_id}/reject", headers=headers)).status_code == 200
            assert (await client.post(f"agent/actions/{rej_action_id}/reject", headers=headers)).status_code == 409
            assert (await client.post(f"agent/actions/{rej_action_id}/confirm", headers=headers)).status_code == 409
            async with async_session_maker() as db:
                rej_mem_cnt = await db.scalar(
                    select(func.count())
                    .select_from(UserMemory)
                    .where(UserMemory.user_id == user.id, UserMemory.memory_key == f"rej_only_{suffix}")
                )
                assert rej_mem_cnt == 0
    finally:
        async with async_session_maker.begin() as db:
            await db.execute(delete(User).where(User.phone == phone))
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("PRISM_TEST_MYSQL") != "1", reason="opt-in MySQL integration test")
async def test_mysql_agent_status_trigger():
    """Exercise all 16 UPDATE pairs without the API's lock or status predicate."""
    assert engine.dialect.name == "mysql"
    try:
        async with engine.connect() as conn:
            # All fixtures and updates are rolled back when the connection closes.
            user = await conn.execute(text(
                "INSERT INTO users (phone, password_hash, is_active, is_verified) "
                "VALUES (:phone, '', 0, 0)"
            ), {"phone": uuid4().hex[:20]})
            states = ("PENDING", "CONFIRMED", "REJECTED", "EXPIRED")
            change = text(
                "UPDATE agent_pending_actions SET status=:new, result_json=JSON_OBJECT('ok', 1) "
                "WHERE id=:id"
            )
            read = text(
                "SELECT status, result_json IS NOT NULL FROM agent_pending_actions WHERE id=:id"
            )
            for old in states:
                key = {"id": str(uuid4())}
                await conn.execute(text(
                    "INSERT INTO agent_pending_actions "
                    "(id, user_id, tool_name, title, summary, payload_json, status) "
                    "VALUES (:id, :uid, 'test', 'test', '', JSON_OBJECT(), :old)"
                ), {**key, "uid": user.lastrowid, "old": old})
                for new in states:
                    savepoint = await conn.begin_nested()
                    if old == "PENDING" or old == new:
                        await conn.execute(change, {**key, "new": new})
                        assert (await conn.execute(read, key)).one() == (new, 1)
                    else:
                        with pytest.raises(DBAPIError) as exc:
                            await conn.execute(change, {**key, "new": new})
                        assert exc.value.orig.args[0] == 1644
                        assert "Invalid Agent action status transition" in str(exc.value.orig)
                        assert (await conn.execute(read, key)).one() == (old, 0)
                    await savepoint.rollback()
                    assert (await conn.execute(read, key)).one() == (old, 0)
    finally:
        await engine.dispose()
