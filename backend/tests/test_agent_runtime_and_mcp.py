"""Comprehensive tests for LangGraph ReAct Runtime, HITL Registry, Memory/Compaction, BM25, and FastMCP."""

from __future__ import annotations

from datetime import date, timedelta
import json
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.agent import AgentPendingAction, AgentTrace, PendingActionStatus, UserMemory
from app.models.chat import ChatMessage, ChatSession, MessageRole
from app.models.health_condition import ConditionStatus, ConditionType, HealthCondition
from app.models.knowledge import Disease, DiseaseFoodRule, FoodItem, KnowledgeOrigin, RecommendationLevel, SourceConfidence, SourceTier
from app.models.meal import FoodCategory, Meal, MealType
from app.models.user import Gender, User
from app.services.agent.context import compact_session_if_needed, count_tokens, select_context_window
from app.services.agent.hybrid_search import calculate_portion_plan, search_foods_hybrid
from app.services.agent.memory import delete_user_memory, format_memories_for_prompt, list_active_memories, upsert_user_memory
from app.services.agent.registry import AgentToolRegistry
from app.services.agent.runtime import DietAgentRuntime
from app.services.knowledge import KnowledgeService
from app.services.mcp.server import create_prism_mcp_server


class _AsyncTestSession:
    def __init__(self, session: Session):
        self.session = session

    def __getattr__(self, name):
        return getattr(self.session, name)

    async def execute(self, *args, **kwargs):
        return self.session.execute(*args, **kwargs)

    async def get(self, *args, **kwargs):
        return self.session.get(*args, **kwargs)

    async def scalar(self, *args, **kwargs):
        return self.session.scalar(*args, **kwargs)

    async def flush(self):
        self.session.flush()

    async def refresh(self, instance):
        self.session.refresh(instance)

    async def delete(self, instance):
        self.session.delete(instance)


@pytest.fixture
def mem_db():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _sqlite_ts(conn, cursor, statement, parameters, context, executemany):
        return statement.replace("CURRENT_TIMESTAMP(6)", "CURRENT_TIMESTAMP"), parameters

    import app.models  # noqa: F401
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as session:
        user = User(phone="13900001234", password_hash="x", nickname="测试", age=28, height=175, weight=70, gender=Gender.MALE)
        session.add(user)
        session.flush()
        foods = [
            FoodItem(
                food_code="chicken_breast", name_zh="鸡胸肉", aliases_json=["鸡胸", "鸡柳"], category="MEAT",
                nutrition_source="USDA FoodData Central", calories_per_100g=165, protein_per_100g=31,
                carbs_per_100g=0, fat_per_100g=3.6, fiber_per_100g=0, sodium_per_100g=74, purine_per_100g=150,
            ),
            FoodItem(
                food_code="brown_rice", name_zh="糙米", aliases_json=["糙米饭"], category="STAPLE",
                nutrition_source="USDA FoodData Central", calories_per_100g=111, protein_per_100g=2.6,
                carbs_per_100g=23, fat_per_100g=0.9, fiber_per_100g=1.8, sodium_per_100g=5, purine_per_100g=12,
            ),
            FoodItem(
                food_code="broccoli", name_zh="西兰花", aliases_json=["绿花椰"], category="VEG",
                nutrition_source="USDA FoodData Central", calories_per_100g=34, protein_per_100g=2.8,
                carbs_per_100g=6.6, fat_per_100g=0.4, fiber_per_100g=2.6, sodium_per_100g=33, purine_per_100g=17,
            ),
            FoodItem(
                food_code="salted_duck_egg", name_zh="咸鸭蛋", aliases_json=["熟咸鸭蛋"], category="EGG",
                nutrition_source="《中国食物成分表标准版（第6版）》编号 112203", calories_per_100g=177,
                protein_per_100g=13.8, carbs_per_100g=0, fat_per_100g=13.5, fiber_per_100g=0,
                sodium_per_100g=1131.0, purine_per_100g=None,
            ),
            FoodItem(
                food_code="sardine", name_zh="沙丁鱼", aliases_json=["鲜沙丁鱼"], category="SEAFOOD",
                nutrition_source="USDA FoodData Central", calories_per_100g=208, protein_per_100g=25,
                carbs_per_100g=0, fat_per_100g=11, fiber_per_100g=0, sodium_per_100g=307, purine_per_100g=345,
            ),
        ]
        session.add_all(foods)
        session.add(Disease(disease_code="gout", name_zh="痛风", summary="控嘌呤"))
        session.flush()
        session.add(
            DiseaseFoodRule(
                rule_code="rule::gout::sardine", disease_code="gout", food_code="sardine",
                recommendation_level=RecommendationLevel.AVOID, summary_note="沙丁鱼嘌呤极高，痛风急性期与缓解期均应避免。",
                source_confidence=SourceConfidence.HIGH, highest_source_tier=SourceTier.TIER_1,
            )
        )
        session.commit()
        yield _AsyncTestSession(session), user
    engine.dispose()


@pytest.mark.asyncio
async def test_context_compaction_and_user_memory_lifecycle(mem_db):
    db, user = mem_db
    assert count_tokens("今日剩余热量 1800 kcal，钠 1500 mg") > 0

    sess = ChatSession(user_id=user.id, title="长对话")
    db.add(sess)
    await db.flush()
    msgs = []
    for idx in range(10):
        m = ChatMessage(session_id=sess.id, role=MessageRole.USER if idx % 2 == 0 else MessageRole.ASSISTANT, content=f"消息记录 {idx}: 西兰花热量低且适合减脂")
        db.add(m)
        await db.flush()
        msgs.append(m)

    summary = await compact_session_if_needed(db, sess, msgs, ai_service=None)
    assert summary is not None and "消息记录 0" in summary
    assert sess.summary_until_message_id == msgs[3].id
    rolling, recent = select_context_window(sess, msgs)
    assert rolling == summary and len(recent) == 6

    mem = await upsert_user_memory(db, user.id, category="DISLIKE", memory_key="dislike_coriander", content="不吃香菜")
    listed = await list_active_memories(db, user.id)
    assert len(listed) == 1 and "不吃香菜" in format_memories_for_prompt(listed)
    assert await delete_user_memory(db, user.id, mem.id) is True
    assert await list_active_memories(db, user.id) == []


@pytest.mark.asyncio
async def test_bm25_hybrid_search_and_portion_calculator(mem_db):
    db, user = mem_db
    gout = HealthCondition(
        user_id=user.id, condition_type=ConditionType.CHRONIC, condition_code="gout", title="痛风", status=ConditionStatus.ACTIVE
    )
    res = await search_foods_hybrid(db, query="绿花椰", conditions=[gout], safe_only=True)
    assert res["items"] and res["items"][0]["food_code"] == "broccoli"

    risk_filtered = await search_foods_hybrid(db, query="沙丁鱼", conditions=[gout], safe_only=True)
    assert all(item["food_code"] != "sardine" for item in risk_filtered["items"])

    plan = await calculate_portion_plan(db, user=user, conditions=[gout], meal_slot="晚餐")
    assert plan["allocations"]
    total_purine = sum(item["purine"] for item in plan["allocations"])
    assert total_purine <= 600


@pytest.mark.asyncio
async def test_hitl_registry_stages_without_mutating_until_confirmed(mem_db):
    db, user = mem_db
    registry = AgentToolRegistry()
    staged = await registry.stage_write_action(
        db,
        user=user,
        conditions=[],
        session_id=None,
        tool_name="propose_save_memory",
        arguments={"category": "DISLIKE", "memory_key": "no_coriander", "content": "不吃香菜和内脏"},
    )
    assert staged["pending_action"]["status"] == "PENDING"
    assert await list_active_memories(db, user.id) == []

    action = db.session.get(AgentPendingAction, staged["pending_action"]["action_id"])
    commit_res = await registry.commit_pending_action(db, user=user, action=action)
    assert "不吃香菜和内脏" in commit_res["message"]
    assert len(await list_active_memories(db, user.id)) == 1


@pytest.mark.asyncio
async def test_langgraph_multi_step_react_runtime_and_trace(mem_db):
    db, user = mem_db
    runtime = DietAgentRuntime()
    sess = ChatSession(user_id=user.id, title="ReAct 多步测试")
    db.add(sess)
    await db.flush()
    u_msg = ChatMessage(session_id=sess.id, role=MessageRole.USER, content="对比鸡胸肉和沙丁鱼，并计算晚餐克数")
    db.add(u_msg)
    await db.flush()

    class _MultiStepFakeLLM:
        def __init__(self):
            self.turn = 0

        def _build_user_context(self, _u, _c):
            return "档案：测试用户"

        async def complete_with_tools(self, *, messages, tools=None, **_kwargs):
            self.turn += 1
            if self.turn == 1:
                return {
                    "content": "",
                    "tool_calls": [
                        {"id": "tc_1", "name": "compare_foods", "arguments": {"food_a": "鸡胸肉", "food_b": "沙丁鱼"}}
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 25, "total_tokens": 145},
                    "model": "mock-react-llm",
                }
            if self.turn == 2:
                assert any(m.get("role") == "tool" for m in messages)
                return {
                    "content": "",
                    "tool_calls": [
                        {"id": "tc_2", "name": "calculate_portion_plan", "arguments": {"meal_slot": "晚餐", "food_names": ["鸡胸肉", "糙米", "西兰花"]}}
                    ],
                    "usage": {"prompt_tokens": 240, "completion_tokens": 20, "total_tokens": 260},
                    "model": "mock-react-llm",
                }
            return {
                "content": "结合营养对比与您的晚餐热量预算，建议优先选择低嘌呤高蛋白的鸡胸肉搭配糙米与西兰花。",
                "tool_calls": [],
                "usage": {"prompt_tokens": 310, "completion_tokens": 45, "total_tokens": 355},
                "model": "mock-react-llm",
            }

    events = []

    async def _collect(ev, data):
        events.append((ev, data))

    from app.services.agent import runtime as rt_mod
    orig_key = rt_mod.settings.agent_api_key
    orig_url = rt_mod.settings.agent_base_url
    orig_model = rt_mod.settings.agent_model
    from pydantic import SecretStr
    rt_mod.settings.agent_api_key = SecretStr("test-key")
    rt_mod.settings.agent_base_url = "https://example.invalid/v1"
    rt_mod.settings.agent_model = "mock-react-llm"
    try:
        res = await runtime.run(
            db=db,
            user=user,
            session=sess,
            history=[u_msg],
            conditions=[],
            user_query="对比鸡胸肉和沙丁鱼，并计算晚餐克数",
            request_id="req-react-test",
            knowledge_service=KnowledgeService(),
            ai_service=_MultiStepFakeLLM(),
            stream=True,
            emit=_collect,
        )
    finally:
        rt_mod.settings.agent_api_key = orig_key
        rt_mod.settings.agent_base_url = orig_url
        rt_mod.settings.agent_model = orig_model

    assert len(res.agent_steps) >= 2
    assert any(s["tool"] == "compare_foods" for s in res.agent_steps)
    assert any(s["tool"] == "calculate_portion_plan" for s in res.agent_steps)
    assert res.chart is not None
    assert "鸡胸肉" in res.markdown
    assert any(ev == "tool_start" for ev, _ in events)
    assert any(ev == "artifact_chart" for ev, _ in events)
    traces = db.session.scalars(select(AgentTrace)).all()
    assert len(traces) == 1 and traces[0].request_id == "req-react-test"


@pytest.mark.asyncio
async def test_fastmcp_server_registers_prism_tools():
    mcp = create_prism_mcp_server()
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "prism_search_foods",
        "prism_compare_foods",
        "prism_evaluate_food_for_conditions",
        "prism_calculate_portion",
    }.issubset(tool_names)
    resources = await mcp.list_resources()
    assert any(str(r.uri) == "prism://catalog/summary" for r in resources)
