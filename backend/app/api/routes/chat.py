"""
AI 对话 API 路由
"""

from typing import Any, AsyncGenerator, List, Optional

import asyncio
from fastapi import APIRouter, HTTPException, Request, Response, status, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
import base64
import json
import logging
import time

from app.api.deps import DbSession, CurrentUser
from app.core.config import settings
from app.models.agent import AgentPendingAction, AgentTrace
from app.models.chat import ChatSession, ChatMessage, MessageRole
from app.services.agent.runtime import diet_agent_runtime
from app.models.health_condition import HealthCondition
from app.models.meal import MealType, FoodCategory
from app.schemas.chat import ChatToolRequest, ChatToolResponse
from app.schemas.chat import (
    ChatMessageCreate,
    ChatSessionCreate,
    ChatMessageResponse,
    ChatSessionResponse,
    ChatSessionDetailResponse,
    FoodRecognitionRequest,
    FoodRecognitionResponse,
    QuickLogRequest
)
from app.schemas.common import PaginatedResponse
from app.schemas.meal import MealResponse
from app.schemas.intake import IntakeConfirmItem, IntakeConfirmRequest, IntakeParseStatus, IntakeSource, TextParseRequest
from app.services.ai_service import doubao_service
from app.services.chat_tools import (
    AGENT_TOOL_DEFINITIONS,
    TEXT_INTAKE_TOOL,
    build_today_intake_context,
    detect_local_chart_or_food_intent,
    execute_agent_tool_call,
    run_chat_visualization_tool,
)
from app.services.intake import IntakeService
from app.services.knowledge import KnowledgeService, write_knowledge_audit_log
from app.services.knowledge.severity import pick_strictest_recommendation_level
from app.models.knowledge import FallbackStatus, KnowledgeOrigin, RecommendationLevel
import uuid

router = APIRouter(prefix="/chat", tags=["AI对话"])
knowledge_service = KnowledgeService()
intake_service = IntakeService()
logger = logging.getLogger(__name__)


async def get_user_conditions(user_id: int, db) -> List[HealthCondition]:
    """获取用户健康状况"""
    result = await db.execute(
        select(HealthCondition).where(HealthCondition.user_id == user_id)
    )
    return list(result.scalars().all())


def _new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def _truncate_text(value: str, max_chars: int) -> str:
    if len(value) <= max_chars:
        return value
    return value[-max_chars:]


async def _load_recent_history(db, session_id: int) -> list[ChatMessage]:
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(settings.chat_history_limit)
    )
    history = list(result.scalars().all())
    history.reverse()
    return history


def _history_to_prompt_messages(history: list[ChatMessage]) -> tuple[list[dict[str, str]], int]:
    max_chars = settings.chat_history_message_max_chars
    messages = []
    history_chars = 0
    for msg in history:
        content = _truncate_text(msg.content or "", max_chars)
        history_chars += len(content)
        messages.append({"role": msg.role.value, "content": content})
    return messages, history_chars


async def _safe_today_intake_context(db, user, conditions) -> Optional[str]:
    try:
        return await build_today_intake_context(db, user, conditions)
    except Exception:
        return None


async def _safe_detect_chart_or_food(db, user, conditions, query: str) -> Optional[dict[str, Any]]:
    try:
        return await detect_local_chart_or_food_intent(
            db,
            user=user,
            conditions=conditions,
            query=query,
            allow_food_card_fallback=not bool(settings.active_agent_api_key),
        )
    except Exception:
        return None


async def _safe_cloud_agent_tool(
    db,
    *,
    messages: list[dict[str, Any]],
    history: list[ChatMessage],
    input_text: str,
    user,
    conditions: list[HealthCondition],
    local_guardrail: Optional[str] = None,
    today_intake_context: Optional[str] = None,
    intake_only: bool = False,
) -> Optional[dict[str, Any]]:
    selector = getattr(doubao_service, "select_agent_tool", None)
    if not callable(selector) or not settings.active_agent_api_key:
        return None
    try:
        selected = await selector(
            messages=messages,
            user=None if intake_only else user,
            conditions=[] if intake_only else conditions,
            tools=[TEXT_INTAKE_TOOL] if intake_only else AGENT_TOOL_DEFINITIONS,
            today_intake_context=today_intake_context,
            local_guardrail=local_guardrail,
        )
        if not selected or not selected.get("name"):
            return None
        arguments = selected.get("arguments") or {}
        if selected["name"] == TEXT_INTAKE_TOOL["function"]["name"]:
            context = None
            if arguments.get("continue_previous_draft") is True:
                previous = next((message for message in reversed(history) if message.role == MessageRole.ASSISTANT), None)
                pending = (previous.attachments or {}).get("intake_draft") if previous else None
                if isinstance(pending, dict) and pending.get("status") == IntakeParseStatus.NEEDS_CLARIFICATION.value:
                    context = pending.get("raw_input_text")
                if not context:
                    return None
            draft = await intake_service.parse_text(
                db,
                user=user,
                conditions=conditions,
                data=TextParseRequest(text=input_text, context_text=context),
                intent_confirmed=True,
            )
            if draft.status == IntakeParseStatus.NEEDS_CLARIFICATION:
                if context:
                    draft.raw_input_text = f"{context}\n{input_text}"[:2000]
                text = draft.follow_up_prompt or "请补充这餐具体吃了什么。"
            elif draft.status == IntakeParseStatus.READY and draft.candidates:
                text = "已生成待确认的饮食草稿，请检查后确认写入日志。"
            else:
                return None
            return {
                "markdown": text,
                "intake_draft": draft.model_dump(mode="json"),
                "agent_steps": [{"tool": "draft_text_intake", "label": "文本记餐", "status": "done"}],
            }
        if intake_only:
            return None
        return await execute_agent_tool_call(
            db,
            user=user,
            conditions=conditions,
            tool_name=str(selected["name"]),
            arguments=arguments,
        )
    except Exception:
        return None


def _is_local_direct_response(summary) -> bool:
    return (
        summary.fallback_status in {FallbackStatus.LOCAL_BLOCKED_NO_CLOUD, FallbackStatus.LOCAL_COMPLETE}
        and bool(summary.local_decisions)
    )


def _knowledge_attachment(
    *,
    response_origin: KnowledgeOrigin,
    summary,
    called_cloud: bool,
    cloud_call_reason: Optional[str],
    cloud_blocked_reason: Optional[str],
) -> dict[str, Any]:
    return {
        "knowledge": {
            "origin": response_origin.value,
            "fallback_status": summary.fallback_status.value,
            "matched_disease_codes": summary.matched_disease_codes,
            "matched_food_codes": summary.matched_food_codes,
            "citations": [citation.model_dump() for citation in summary.citations],
            "unmapped_conditions": summary.unmapped_conditions,
            "called_cloud": called_cloud,
            "cloud_call_reason": cloud_call_reason,
            "cloud_blocked_reason": cloud_blocked_reason,
        }
    }


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _log_chat_timing(request_id: str, timings: dict[str, Any]) -> None:
    safe_timings = {"request_id": request_id, **timings}
    logging.getLogger("uvicorn.error").info(
        "chat_timing %s",
        json.dumps(safe_timings, ensure_ascii=False, sort_keys=True),
    )


async def _commit_if_supported(db) -> None:
    commit = getattr(db, "commit", None)
    if commit:
        await commit()


async def _rollback_if_supported(db) -> None:
    rollback = getattr(db, "rollback", None)
    if rollback:
        await rollback()


@router.post("/sessions", response_model=ChatSessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    data: ChatSessionCreate,
    current_user: CurrentUser,
    db: DbSession
):
    """创建新的对话会话"""
    session = ChatSession(
        user_id=current_user.id,
        title=data.title
    )
    db.add(session)
    await db.flush()
    await db.refresh(session)
    
    return ChatSessionResponse(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=0
    )


@router.get("/sessions", response_model=PaginatedResponse[ChatSessionResponse])
async def list_sessions(
    current_user: CurrentUser,
    db: DbSession,
    page: int = 1,
    size: int = 20
):
    """获取对话会话列表"""
    # 计算偏移量
    offset = (page - 1) * size
    
    # 构建查询：联合查询会话和消息计数
    from sqlalchemy import func
    
    # 基础查询
    query = (
        select(
            ChatSession,
            func.count(ChatMessage.id).label("message_count")
        )
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .where(ChatSession.user_id == current_user.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc())
    )
    
    # 获取总数
    count_query = select(func.count(ChatSession.id)).where(ChatSession.user_id == current_user.id)
    total = (await db.execute(count_query)).scalar_one()
    
    # 应用分页
    result = await db.execute(query.offset(offset).limit(size))
    rows = result.all()
    
    responses = []
    for session, message_count in rows:
        responses.append(ChatSessionResponse(
            id=session.id,
            title=session.title,
            created_at=session.created_at,
            updated_at=session.updated_at,
            message_count=message_count
        ))
    
    return PaginatedResponse(
        items=responses,
        total=total,
        page=page,
        page_size=size,
        total_pages=(total + size - 1) // size
    )


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailResponse)
async def get_session(session_id: int, current_user: CurrentUser, db: DbSession):
    """获取对话会话详情（含消息列表）"""
    result = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == current_user.id
        )
    )
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="会话不存在"
        )
    
    # 获取消息
    msg_result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at)
    )
    messages = msg_result.scalars().all()
    
    return ChatSessionDetailResponse(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        messages=[ChatMessageResponse.model_validate(m) for m in messages]
    )


def _extract_clarification_context(history: list[ChatMessage]) -> Optional[str]:
    previous = next((m for m in reversed(history) if m.role == MessageRole.ASSISTANT), None)
    pending = (previous.attachments or {}).get("intake_draft") if previous else None
    if isinstance(pending, dict) and pending.get("status") == IntakeParseStatus.NEEDS_CLARIFICATION.value:
        return pending.get("raw_input_text")
    return None


def _build_message_attachments(
    *,
    run_res,
    summary,
) -> dict[str, Any]:
    if run_res.knowledge is not None:
        attachments: dict[str, Any] = {"knowledge": run_res.knowledge}
    else:
        attachments = _knowledge_attachment(
            response_origin=KnowledgeOrigin(run_res.origin),
            summary=summary,
            called_cloud=run_res.called_cloud,
            cloud_call_reason=run_res.cloud_call_reason,
            cloud_blocked_reason=run_res.cloud_blocked_reason,
        )
    if run_res.chart is not None:
        attachments["chart"] = run_res.chart
    if run_res.agent_steps:
        attachments["agent_steps"] = run_res.agent_steps
    if run_res.pending_action is not None:
        attachments["pending_action"] = run_res.pending_action
    if run_res.intake_draft is not None:
        attachments["intake_draft"] = run_res.intake_draft
    attachments["usage"] = run_res.usage.model_dump()
    return attachments


async def _link_pending_action_message(db, pending_action: Optional[dict[str, Any]], message_id: int) -> None:
    if not pending_action or not pending_action.get("action_id"):
        return
    if isinstance(db, AsyncSession):
        try:
            async with db.begin_nested():
                row = (
                    await db.execute(
                        select(AgentPendingAction).where(AgentPendingAction.id == str(pending_action["action_id"]))
                    )
                ).scalar_one_or_none()
                if row is not None:
                    row.message_id = message_id
                    await db.flush()
        except SQLAlchemyError:
            logger.warning("Failed to link pending action %s to message %s", pending_action.get("action_id"), message_id, exc_info=True)
        return
    try:
        row = (
            await db.execute(
                select(AgentPendingAction).where(AgentPendingAction.id == str(pending_action["action_id"]))
            )
        ).scalar_one_or_none()
        if row is not None:
            row.message_id = message_id
            await db.flush()
    except Exception:
        logger.debug("Skipping pending action message link on mock/lightweight db", exc_info=True)


async def _link_trace_message(db, trace_id: Optional[int], message_id: int) -> None:
    if not trace_id:
        return
    if isinstance(db, AsyncSession):
        try:
            async with db.begin_nested():
                row = (
                    await db.execute(select(AgentTrace).where(AgentTrace.id == trace_id))
                ).scalar_one_or_none()
                if row is not None:
                    row.message_id = message_id
                    await db.flush()
        except SQLAlchemyError:
            logger.warning("Failed to link agent trace %s to message %s", trace_id, message_id, exc_info=True)
        return
    try:
        row = (await db.execute(select(AgentTrace).where(AgentTrace.id == trace_id))).scalar_one_or_none()
        if row is not None:
            row.message_id = message_id
            await db.flush()
    except Exception:
        logger.debug("Skipping trace message link on mock/lightweight db", exc_info=True)


@router.post("/sessions/{session_id}/messages", response_model=ChatMessageResponse)
async def send_message(
    session_id: int,
    data: ChatMessageCreate,
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
):
    """发送消息并通过 LangGraph DietAgentRuntime 获取多步 Agent 回复。"""
    request_id = _new_request_id()
    response.headers["X-Request-ID"] = request_id
    total_start = time.perf_counter()

    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")

    user_message = ChatMessage(
        session_id=session_id,
        role=MessageRole.USER,
        content=data.content,
        attachments=data.attachments,
    )
    db.add(user_message)
    await db.flush()

    history = await _load_recent_history(db, session_id)
    messages, _ = _history_to_prompt_messages(history)
    conditions = await get_user_conditions(current_user.id, db)

    summary = await knowledge_service.summarize_query_for_user(
        db, user=current_user, conditions=conditions, query=data.content
    )

    class _SyncSummaryKnowledge:
        async def summarize_query_for_user(self, *_args, **_kwargs):
            return summary

        def render_local_markdown(self, s):
            return knowledge_service.render_local_markdown(s)

        def build_local_guardrail(self, s):
            return knowledge_service.build_local_guardrail(s)

    run_res = await diet_agent_runtime.run(
        db=db,
        user=current_user,
        session=session,
        history=history,
        conditions=conditions,
        user_query=data.content,
        request_id=request_id,
        knowledge_service=_SyncSummaryKnowledge(),
        ai_service=doubao_service,
        stream=False,
        previous_clarification_context=_extract_clarification_context(history),
        fallback_history_messages=messages,
        intake_service=intake_service,
    )

    attachments = _build_message_attachments(run_res=run_res, summary=summary)
    assistant_message = ChatMessage(
        session_id=session_id,
        role=MessageRole.ASSISTANT,
        content=run_res.markdown,
        attachments=attachments,
        model=run_res.model_name or "diet_agent",
        tokens_used=run_res.usage.total_tokens or None,
    )
    db.add(assistant_message)
    await db.flush()
    await db.refresh(assistant_message)
    await _link_pending_action_message(db, run_res.pending_action, assistant_message.id)
    await _link_trace_message(db, run_res.trace_id, assistant_message.id)

    response_origin = KnowledgeOrigin(run_res.origin)
    await write_knowledge_audit_log(
        db,
        user_id=current_user.id,
        route_name="/api/chat/sessions/{session_id}/messages",
        chat_session_id=session_id,
        chat_message_id=assistant_message.id,
        query_excerpt=data.content,
        origin=response_origin,
        fallback_status=summary.fallback_status,
        matched_disease_codes=summary.matched_disease_codes,
        matched_food_codes=summary.matched_food_codes,
        unmapped_conditions=summary.unmapped_conditions,
        local_decision_level=pick_strictest_recommendation_level(summary.local_decisions),
        called_cloud=run_res.called_cloud,
        cloud_call_reason=run_res.cloud_call_reason,
        cloud_blocked_reason=run_res.cloud_blocked_reason,
    )
    _log_chat_timing(
        request_id,
        {
            "request_type": "json",
            "chat_total_ms": _elapsed_ms(total_start),
            "origin": run_res.origin,
            "fallback_status": summary.fallback_status.value,
            "steps": len(run_res.agent_steps),
            "total_tokens": run_res.usage.total_tokens,
        },
    )
    return ChatMessageResponse.model_validate(assistant_message)


@router.post("/sessions/{session_id}/messages/stream")
async def send_message_stream(
    session_id: int,
    data: ChatMessageCreate,
    current_user: CurrentUser,
    db: DbSession,
    request: Request = None,
):
    """通过 LangGraph DietAgentRuntime 实时流式推送工具轨迹、图表、HITL 确认卡与综合回答。"""
    request_id = _new_request_id()

    async def event_stream() -> AsyncGenerator[str, None]:
        total_start = time.perf_counter()
        summary = None
        response_origin = KnowledgeOrigin.CLOUD_SUPPLEMENT

        yield _sse_event("meta", {"request_id": request_id, "session_id": session_id})

        try:
            yield _sse_event("status", {"stage": "session_lookup", "message": "正在确认会话..."})
            result = await db.execute(
                select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
            )
            session = result.scalar_one_or_none()
            if not session:
                yield _sse_event("error", {"message": "会话不存在", "request_id": request_id})
                return

            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.USER,
                content=data.content,
                attachments=data.attachments,
            )
            db.add(user_message)
            await db.flush()

            history = await _load_recent_history(db, session_id)
            messages, _ = _history_to_prompt_messages(history)
            conditions = await get_user_conditions(current_user.id, db)

            captured_summary: dict[str, Any] = {}

            class _StreamSummaryWrapper:
                async def summarize_query_for_user(self, *args, **kwargs):
                    res = await knowledge_service.summarize_query_for_user(*args, **kwargs)
                    captured_summary["value"] = res
                    return res

                def render_local_markdown(self, s):
                    return knowledge_service.render_local_markdown(s)

                def build_local_guardrail(self, s):
                    return knowledge_service.build_local_guardrail(s)

            queue: asyncio.Queue[Optional[tuple[str, dict[str, Any]]]] = asyncio.Queue()

            async def _emit_to_queue(ev: str, payload: dict[str, Any]) -> None:
                await queue.put((ev, payload))

            async def _check_disconnected() -> bool:
                if request is None:
                    return False
                try:
                    return await request.is_disconnected()
                except Exception:
                    return False

            async def _runner():
                try:
                    return await diet_agent_runtime.run(
                        db=db,
                        user=current_user,
                        session=session,
                        history=history,
                        conditions=conditions,
                        user_query=data.content,
                        request_id=request_id,
                        knowledge_service=_StreamSummaryWrapper(),
                        ai_service=doubao_service,
                        stream=True,
                        emit=_emit_to_queue,
                        is_disconnected=_check_disconnected,
                        previous_clarification_context=_extract_clarification_context(history),
                        fallback_history_messages=messages,
                        intake_service=intake_service,
                    )
                finally:
                    await queue.put(None)

            task = asyncio.create_task(_runner())
            while True:
                item = await queue.get()
                if item is None:
                    break
                ev, payload = item
                yield _sse_event(ev, payload)

            run_res = await task
            summary = captured_summary.get("value")
            if summary is None:
                summary = await knowledge_service.summarize_query_for_user(
                    db, user=current_user, conditions=conditions, query=data.content
                )

            response_origin = KnowledgeOrigin(run_res.origin)
            attachments = _build_message_attachments(run_res=run_res, summary=summary)

            assistant_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.ASSISTANT,
                content=run_res.markdown,
                attachments=attachments,
                model=run_res.model_name or "diet_agent",
                tokens_used=run_res.usage.total_tokens or None,
            )
            db.add(assistant_message)
            await db.flush()
            await db.refresh(assistant_message)
            await _link_pending_action_message(db, run_res.pending_action, assistant_message.id)
            await _link_trace_message(db, run_res.trace_id, assistant_message.id)
            await _commit_if_supported(db)

            yield _sse_event(
                "done",
                {
                    "request_id": request_id,
                    "message_id": assistant_message.id,
                    "origin": response_origin.value,
                    "fallback_status": summary.fallback_status.value,
                    "attachments": attachments,
                },
            )

            try:
                await write_knowledge_audit_log(
                    db,
                    user_id=current_user.id,
                    route_name="/api/chat/sessions/{session_id}/messages/stream",
                    chat_session_id=session_id,
                    chat_message_id=assistant_message.id,
                    query_excerpt=data.content,
                    origin=response_origin,
                    fallback_status=summary.fallback_status,
                    matched_disease_codes=summary.matched_disease_codes,
                    matched_food_codes=summary.matched_food_codes,
                    unmapped_conditions=summary.unmapped_conditions,
                    local_decision_level=pick_strictest_recommendation_level(summary.local_decisions),
                    called_cloud=run_res.called_cloud,
                    cloud_call_reason=run_res.cloud_call_reason,
                    cloud_blocked_reason=run_res.cloud_blocked_reason,
                )
                await _commit_if_supported(db)
            except Exception:
                await _rollback_if_supported(db)
                logger.warning("Streaming chat audit write failed", extra={"request_id": request_id})

            _log_chat_timing(
                request_id,
                {
                    "request_type": "stream",
                    "chat_total_ms": _elapsed_ms(total_start),
                    "origin": run_res.origin,
                    "fallback_status": summary.fallback_status.value,
                    "steps": len(run_res.agent_steps),
                    "total_tokens": run_res.usage.total_tokens,
                },
            )
        except Exception as exc:
            await _rollback_if_supported(db)
            logger.exception("Streaming chat failed", extra={"request_id": request_id})
            yield _sse_event(
                "error",
                {
                    "request_id": request_id,
                    "message": str(exc) or "生成失败，请稍后重试。",
                },
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Request-ID": request_id,
        },
    )


@router.post("/sessions/{session_id}/tool", response_model=ChatToolResponse)
async def run_chat_tool(
    session_id: int,
    data: ChatToolRequest,
    current_user: CurrentUser,
    db: DbSession,
):
    """运行内置实时数据分析与可视化图表工具并持久化到对话历史。"""
    result = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == current_user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="会话不存在",
        )

    conditions = await get_user_conditions(current_user.id, db)
    try:
        tool_result = await run_chat_visualization_tool(
            db,
            user=current_user,
            conditions=conditions,
            tool_id=data.tool_id,
            params=data.params,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    user_message = ChatMessage(
        session_id=session_id,
        role=MessageRole.USER,
        content=tool_result["user_prompt"],
        attachments={"tool_call": {"tool_id": data.tool_id, "params": data.params}},
    )
    db.add(user_message)
    await db.flush()
    await db.refresh(user_message)

    attachments: dict[str, Any] = {
        "knowledge": tool_result["knowledge"],
        "chart": tool_result["chart"],
    }
    if tool_result.get("agent_steps"):
        attachments["agent_steps"] = tool_result["agent_steps"]
    assistant_message = ChatMessage(
        session_id=session_id,
        role=MessageRole.ASSISTANT,
        content=tool_result["markdown"],
        attachments=attachments,
        model="local_tool",
    )
    db.add(assistant_message)
    await db.flush()
    await db.refresh(assistant_message)
    await _commit_if_supported(db)

    return ChatToolResponse(
        user_message=ChatMessageResponse.model_validate(user_message),
        assistant_message=ChatMessageResponse.model_validate(assistant_message),
    )


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: int, current_user: CurrentUser, db: DbSession):
    """删除对话会话"""
    result = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == current_user.id
        )
    )
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="会话不存在"
        )
    
    await db.delete(session)
    await db.flush()
    
    return {"success": True, "message": "删除成功"}


@router.post("/recognize-food", response_model=FoodRecognitionResponse)
async def recognize_food(
    data: FoodRecognitionRequest,
    current_user: CurrentUser,
    db: DbSession
):
    """
    识别食物图片
    
    上传食物图片，AI 识别并返回营养成分分析
    """
    # 获取用户健康状况
    conditions = await get_user_conditions(current_user.id, db)
    
    # 调用 AI 识别
    foods, ai_response = await doubao_service.recognize_food(
        image_base64=data.image_base64,
        user=current_user,
        conditions=conditions,
        image_type=data.image_type,
        user_prompt=data.prompt,
    )
    
    matched_disease_codes: list[str] = []
    matched_food_codes: list[str] = []
    strictest_level = None
    fallback_status = FallbackStatus.NO_LOCAL_MATCH_ALLOW_CLOUD
    local_notes: list[str] = []
    for food in foods:
        decision = await knowledge_service.evaluate_food_for_user(
            db,
            user=current_user,
            conditions=conditions,
            food_name=food.food_name,
        )
        matched_disease_codes.extend(decision.matched_disease_codes)
        if decision.food_code:
            matched_food_codes.append(decision.food_code)
        if decision.recommendation_level in {RecommendationLevel.AVOID, RecommendationLevel.LIMIT}:
            food.warnings.append(f"本地规则：{decision.food_name} -> {decision.recommendation_level.value}")
            food.warnings.extend(decision.hard_blocks)
            local_notes.append(f"{decision.food_name}：{decision.recommendation_level.value}，{decision.summary}")
        strictest_level = _pick_stricter_level(strictest_level, decision.recommendation_level)
        fallback_status = decision.fallback_status if decision.fallback_status == FallbackStatus.LOCAL_BLOCKED_NO_CLOUD else fallback_status

    if local_notes:
        ai_response = "本地规则提示：\n- " + "\n- ".join(local_notes) + "\n\n" + ai_response

    await write_knowledge_audit_log(
        db,
        user_id=current_user.id,
        route_name="/api/chat/recognize-food",
        query_excerpt="image_base64",
        origin=KnowledgeOrigin.MIXED if foods else KnowledgeOrigin.CLOUD_SUPPLEMENT,
        fallback_status=fallback_status,
        matched_disease_codes=_dedupe(matched_disease_codes),
        matched_food_codes=_dedupe(matched_food_codes),
        local_decision_level=strictest_level,
        called_cloud=True,
        cloud_call_reason="图片识别依赖主多模态模型，本地规则在识别后补充校验。",
    )

    return FoodRecognitionResponse(
        success=len(foods) > 0,
        foods=foods,
        ai_response=ai_response
    )


@router.post("/recognize-food/upload", response_model=FoodRecognitionResponse)
async def recognize_food_upload(
    file: UploadFile = File(...),
    prompt: Optional[str] = Form(None),
    current_user: CurrentUser = None,
    db: DbSession = None
):
    """
    上传图片文件进行食物识别
    """
    # 验证文件类型
    if not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请上传图片文件"
        )
    
    # 读取并编码
    content = await file.read()
    
    # 检查文件大小
    from app.core.config import settings
    max_size = settings.max_upload_size_mb * 1024 * 1024
    if len(content) > max_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"文件大小超过限制（最大 {settings.max_upload_size_mb}MB）"
        )
    
    image_base64 = base64.b64encode(content).decode("utf-8")
    
    # 获取用户健康状况
    conditions = await get_user_conditions(current_user.id, db)
    
    # 调用 AI 识别
    foods, ai_response = await doubao_service.recognize_food(
        image_base64=image_base64,
        user=current_user,
        conditions=conditions,
        image_type=file.content_type.split("/", 1)[1] if file.content_type else "jpeg",
        user_prompt=prompt,
    )
    
    matched_disease_codes: list[str] = []
    matched_food_codes: list[str] = []
    strictest_level = None
    fallback_status = FallbackStatus.NO_LOCAL_MATCH_ALLOW_CLOUD
    local_notes: list[str] = []
    for food in foods:
        decision = await knowledge_service.evaluate_food_for_user(
            db,
            user=current_user,
            conditions=conditions,
            food_name=food.food_name,
        )
        matched_disease_codes.extend(decision.matched_disease_codes)
        if decision.food_code:
            matched_food_codes.append(decision.food_code)
        if decision.recommendation_level in {RecommendationLevel.AVOID, RecommendationLevel.LIMIT}:
            food.warnings.append(f"本地规则：{decision.food_name} -> {decision.recommendation_level.value}")
            food.warnings.extend(decision.hard_blocks)
            local_notes.append(f"{decision.food_name}：{decision.recommendation_level.value}，{decision.summary}")
        strictest_level = _pick_stricter_level(strictest_level, decision.recommendation_level)
        fallback_status = decision.fallback_status if decision.fallback_status == FallbackStatus.LOCAL_BLOCKED_NO_CLOUD else fallback_status

    if local_notes:
        ai_response = "本地规则提示：\n- " + "\n- ".join(local_notes) + "\n\n" + ai_response

    await write_knowledge_audit_log(
        db,
        user_id=current_user.id,
        route_name="/api/chat/recognize-food/upload",
        query_excerpt=file.filename,
        origin=KnowledgeOrigin.MIXED if foods else KnowledgeOrigin.CLOUD_SUPPLEMENT,
        fallback_status=fallback_status,
        matched_disease_codes=_dedupe(matched_disease_codes),
        matched_food_codes=_dedupe(matched_food_codes),
        local_decision_level=strictest_level,
        called_cloud=True,
        cloud_call_reason="图片识别依赖主多模态模型，本地规则在识别后补充校验。",
    )

    return FoodRecognitionResponse(
        success=len(foods) > 0,
        foods=foods,
        ai_response=ai_response
    )


def _pick_stricter_level(current, candidate):
    if candidate is None:
        return current
    if current is None:
        return candidate
    order = {
        RecommendationLevel.RECOMMEND: 0,
        RecommendationLevel.MODERATE: 1,
        RecommendationLevel.CONDITIONAL: 2,
        RecommendationLevel.INSUFFICIENT: 3,
        RecommendationLevel.LIMIT: 4,
        RecommendationLevel.AVOID: 5,
    }
    return candidate if order[candidate] > order[current] else current


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


@router.post("/quick-log", response_model=MealResponse, status_code=status.HTTP_201_CREATED)
async def quick_log_from_recognition(
    data: QuickLogRequest,
    current_user: CurrentUser,
    db: DbSession
):
    """
    快速从识别结果添加饮食记录（前端传入 food_item）
    """
    if data.session_id is not None:
        session_result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == data.session_id,
                ChatSession.user_id == current_user.id
            )
        )
        if not session_result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在"
            )

    try:
        meal_type = MealType(data.meal_type.upper())
    except Exception:
        meal_type = MealType.DINNER

    try:
        category = FoodCategory(data.food_item.category.upper())
    except Exception:
        category = FoodCategory.STAPLE

    nutrition = data.food_item.nutrition
    conditions = await get_user_conditions(current_user.id, db)
    result = await intake_service.confirm(
        db,
        user=current_user,
        conditions=conditions,
        data=IntakeConfirmRequest(
            source=IntakeSource.AI_QUICK_LOG,
            raw_summary="chat quick log",
            candidates=[
                IntakeConfirmItem(
                    draft_id=str(uuid.uuid4()),
                    source=IntakeSource.AI_QUICK_LOG,
                    meal_type=meal_type,
                    category=category,
                    food_name=data.food_item.food_name,
                    amount_text=data.food_item.estimated_portion or "1份",
                    confidence=0.75,
                    calories=nutrition.calories,
                    sodium=nutrition.sodium,
                    purine=nutrition.purine,
                    protein=nutrition.protein,
                    carbs=nutrition.carbs,
                    fat=nutrition.fat,
                    fiber=nutrition.fiber,
                    estimated_fields=[
                        "amount",
                        "calories",
                        "sodium",
                        "purine",
                        "protein",
                        "carbs",
                        "fat",
                        "fiber",
                    ],
                    estimated_notes=["来自聊天图片识别结果，确认时已重新执行本地规则。"],
                    origin=KnowledgeOrigin.CLOUD_SUPPLEMENT,
                    fallback_status=FallbackStatus.NO_LOCAL_MATCH_ALLOW_CLOUD,
                )
            ],
        ),
    )

    if not result.meals:
        detail = result.failed_items[0].reason if result.failed_items else "快捷记录失败"
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    return result.meals[0]
