"""LangGraph Multi-Step ReAct Runtime for PRISM Diet Management Agent."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.agent import AgentTrace
from app.models.chat import ChatMessage, ChatSession
from app.models.health_condition import HealthCondition
from app.models.knowledge import FallbackStatus, KnowledgeOrigin
from app.models.user import User
from app.services.agent.context import (
    build_usage_pct,
    compact_session_if_needed,
    count_messages_tokens,
    count_tokens,
    select_context_window,
)
from app.services.agent.memory import format_memories_for_prompt, list_active_memories
from app.services.agent.protocol import AgentRunResult, AgentUsage, ToolAccessLevel
from app.services.agent.registry import agent_tool_registry
from app.services.ai_service import SYSTEM_PROMPT
from app.services.chat_tools import build_today_intake_context, detect_local_chart_or_food_intent

logger = logging.getLogger(__name__)

MAX_REACT_STEPS = 4
TOOL_TIMEOUT_SECONDS = 25.0

EventEmitter = Callable[[str, Dict[str, Any]], Awaitable[None]]


class AgentGraphState(TypedDict, total=False):
    user_query: str
    request_id: str
    step_count: int
    max_steps: int
    guardrail_locked: bool
    local_guardrail: Optional[str]
    summary: Any
    today_intake_context: Optional[str]
    memories_text: str
    rolling_summary: Optional[str]
    working_messages: List[Dict[str, Any]]
    tool_schemas: List[Dict[str, Any]]
    pending_tool_calls: List[Dict[str, Any]]
    seen_calls: List[str]
    agent_steps: List[Dict[str, Any]]
    chart: Optional[Dict[str, Any]]
    tool_knowledge: Optional[Dict[str, Any]]
    pending_action: Optional[Dict[str, Any]]
    intake_draft: Optional[Dict[str, Any]]
    final_markdown: str
    skip_cloud_synthesis: bool
    called_cloud: bool
    cloud_call_reason: Optional[str]
    cloud_blocked_reason: Optional[str]
    origin: str
    fallback_status: str
    model_name: Optional[str]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    tokens_per_sec: Optional[float]
    stream_output: bool
    aborted: bool


def _compact_tool_observation(result: Dict[str, Any]) -> str:
    payload: Dict[str, Any] = {
        "markdown": (result.get("markdown") or "")[:900],
    }
    if result.get("chart"):
        c = result["chart"]
        payload["chart_attached"] = {
            "chart_type": c.get("chart_type"),
            "title": c.get("title"),
            "summary": c.get("summary"),
        }
    if result.get("items"):
        payload["items"] = result["items"][:5]
    if result.get("allocations"):
        payload["allocations"] = result["allocations"]
    return json.dumps(payload, ensure_ascii=False)[:1400]


def _pick_local_tool_hint(query: str) -> Optional[str]:
    q = (query or "").lower()
    if any(k in q for k in ("记住", "我不吃", "我不喝", "忌口习惯", "帮我记住")):
        return "propose_save_memory"
    if any(k in q for k in ("克数", "几克", "多少克", "吃多少合适", "精确搭配")):
        return "calculate_portion_plan"
    return None


class DietAgentRuntime:
    """Orchestrates guardrail checking, memory/context preparation, and multi-step ReAct loops via LangGraph."""

    async def run(
        self,
        *,
        db: AsyncSession,
        user: User,
        session: Optional[ChatSession],
        history: Sequence[ChatMessage],
        conditions: Sequence[HealthCondition],
        user_query: str,
        request_id: str,
        knowledge_service: Any,
        ai_service: Any,
        stream: bool = False,
        emit: Optional[EventEmitter] = None,
        is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
        previous_clarification_context: Optional[str] = None,
        fallback_history_messages: Optional[List[Dict[str, Any]]] = None,
        intake_service: Any = None,
    ) -> AgentRunResult:
        started = time.perf_counter()

        async def _emit(event: str, data: Dict[str, Any]) -> None:
            if emit is not None:
                await emit(event, data)

        async def _check_aborted() -> bool:
            if is_disconnected is None:
                return False
            try:
                return bool(await is_disconnected())
            except Exception:
                return False

        def _should_skip_local_guardrail_only(summary: Any, query: str) -> bool:
            if not summary:
                return False
            is_direct = (
                summary.fallback_status in {FallbackStatus.LOCAL_BLOCKED_NO_CLOUD, FallbackStatus.LOCAL_COMPLETE}
                and bool(summary.local_decisions)
            )
            if not is_direct:
                return False
            q = (query or "").lower()
            # Compound requests asking for comparison, chart, trend, or meal planning still run tools while keeping guardrail locked
            if any(k in q for k in ("对比", "比较", "vs", "趋势", "红黑榜", "克数", "怎么搭配", "配餐")):
                return False
            if summary.fallback_status == FallbackStatus.LOCAL_COMPLETE and any(
                k in q for k in ("吃了", "喝了", "记餐", "记录", "记住", "我不吃", "我不喝", "帮我记")
            ):
                return False
            return True

        async def guardrail_check(state: AgentGraphState) -> AgentGraphState:
            await _emit("status", {"stage": "knowledge_check", "message": "正在核验慢病与过敏安全护栏..."})
            summary = await knowledge_service.summarize_query_for_user(
                db,
                user=user,
                conditions=list(conditions),
                query=state["user_query"],
            )
            locked = summary.fallback_status == FallbackStatus.LOCAL_BLOCKED_NO_CLOUD
            guardrail = knowledge_service.build_local_guardrail(summary)
            steps = list(state.get("agent_steps") or [])
            if getattr(summary, "local_decisions", None):
                steps.append(
                    {
                        "step_index": len(steps) + 1,
                        "tool": "check_clinical_guardrail",
                        "label": "慢病与过敏安全护栏",
                        "access_level": ToolAccessLevel.READ.value,
                        "status": "done",
                        "latency_ms": 0.0,
                        "detail": ", ".join(summary.matched_disease_codes[:3]) or "安全核验",
                    }
                )
            if _should_skip_local_guardrail_only(summary, state["user_query"]):
                md = knowledge_service.render_local_markdown(summary)
                reason = (
                    "本地命中过敏、AVOID 或 LIMIT 约束，云端不得放宽。"
                    if locked
                    else "本地知识已足够回答当前问题，无需调用云端。"
                )
                return {
                    "summary": summary,
                    "guardrail_locked": locked,
                    "local_guardrail": guardrail,
                    "agent_steps": steps,
                    "final_markdown": md,
                    "skip_cloud_synthesis": True,
                    "called_cloud": False,
                    "cloud_blocked_reason": reason,
                    "origin": summary.origin.value,
                    "fallback_status": summary.fallback_status.value,
                }
            return {
                "summary": summary,
                "guardrail_locked": locked,
                "local_guardrail": guardrail,
                "agent_steps": steps,
                "origin": summary.origin.value,
                "fallback_status": summary.fallback_status.value,
            }

        def _is_real_session() -> bool:
            return isinstance(db, AsyncSession)

        async def prepare_context(state: AgentGraphState) -> AgentGraphState:
            if state.get("skip_cloud_synthesis"):
                return {}

            try:
                memories = await list_active_memories(db, user.id, limit=12)
                memories_text = format_memories_for_prompt(memories)
            except SQLAlchemyError:
                logger.error("Failed to load active user memories for user_id=%s", user.id, exc_info=True)
                raise
            except Exception:
                if _is_real_session():
                    raise
                logger.debug("Skipping active memories on mock/lightweight db", exc_info=True)
                memories_text = ""

            try:
                if _is_real_session():
                    async with db.begin_nested():
                        rolling = await compact_session_if_needed(db, session, history, ai_service=ai_service)
                else:
                    rolling = await compact_session_if_needed(db, session, history, ai_service=ai_service)
                rolling, recent_msgs = select_context_window(session, history)
            except SQLAlchemyError:
                logger.warning("Session rolling compaction failed; savepoint rolled back", exc_info=True)
                rolling = getattr(session, "rolling_summary", None) if session is not None else None
                recent_msgs = list(history[-6:])
            except Exception:
                if _is_real_session():
                    raise
                logger.debug("Skipping rolling compaction on mock/lightweight db", exc_info=True)
                rolling = getattr(session, "rolling_summary", None) if session is not None else None
                recent_msgs = list(history[-6:])

            try:
                today_ctx = await build_today_intake_context(db, user, conditions)
            except SQLAlchemyError:
                logger.error("Failed to build today intake context for user_id=%s", user.id, exc_info=True)
                raise
            except Exception:
                if _is_real_session():
                    raise
                logger.debug("Skipping today intake context on mock/lightweight db", exc_info=True)
                today_ctx = None

            if hasattr(ai_service, "_build_user_context"):
                user_ctx = ai_service._build_user_context(user, list(conditions))
            else:
                user_ctx = f"用户ID: {user.id}"

            if today_ctx:
                user_ctx = f"{user_ctx}\n\n当日实际饮食记录与剩余额度：\n{today_ctx}"
            if memories_text:
                user_ctx = f"{user_ctx}\n\n跨会话长期饮食记忆：\n{memories_text}"
            if rolling:
                user_ctx = f"{user_ctx}\n\n历史对话压缩摘要：\n{rolling}"

            sys_prompt = SYSTEM_PROMPT.format(user_context=user_ctx)
            sys_prompt += (
                "\n\n工具调度准则：\n"
                "- 你是一个多步饮食管理 Agent，可连续或并行调用工具查额度、做对比、算精确克数、混合检索或查询外部库。\n"
                "- 涉及记餐、删改餐食、添加慢病/过敏、改身体参数或记住用户长期偏好的操作，必须调用对应的写工具生成确认卡，绝不可口头假装已保存。\n"
                "- 收到工具观测结果后，直接用真实数字给出可执行建议；若本地命中过敏或 AVOID/LIMIT，严禁放宽结论。"
            )
            if state.get("local_guardrail"):
                sys_prompt += f"\n\n本地强制安全约束：\n{state['local_guardrail']}"

            if recent_msgs:
                hist_dicts = [{"role": m.role.value, "content": (m.content or "")[:800]} for m in recent_msgs]
            else:
                hist_dicts = list(fallback_history_messages or [{"role": "user", "content": state["user_query"]}])

            working = [{"role": "system", "content": sys_prompt}, *hist_dicts]
            schemas = await agent_tool_registry.get_openai_tool_schemas(include_mcp=True)
            prompt_tok = count_messages_tokens(working)

            return {
                "today_intake_context": today_ctx,
                "memories_text": memories_text,
                "rolling_summary": rolling,
                "working_messages": working,
                "tool_schemas": schemas,
                "prompt_tokens": prompt_tok,
            }

        async def agent_step(state: AgentGraphState) -> AgentGraphState:
            if state.get("skip_cloud_synthesis"):
                return {"pending_tool_calls": []}
            if await _check_aborted():
                return {"aborted": True, "pending_tool_calls": []}

            step_num = int(state.get("step_count") or 0)
            max_steps = int(state.get("max_steps") or MAX_REACT_STEPS)
            has_complete_tools = callable(getattr(ai_service, "complete_with_tools", None))
            cloud_enabled = bool(settings.active_agent_api_key) and has_complete_tools

            # Fallback/offline or legacy select_agent_tool / FakeDoubaoService path (step 0)
            if not cloud_enabled:
                legacy_selector = getattr(ai_service, "select_agent_tool", None)
                if step_num == 0 and settings.active_agent_api_key and callable(legacy_selector):
                    try:
                        selected = await legacy_selector(
                            messages=state["working_messages"],
                            user=user,
                            conditions=list(conditions),
                            tools=state["tool_schemas"],
                            today_intake_context=state.get("today_intake_context"),
                            local_guardrail=state.get("local_guardrail"),
                        )
                    except Exception:
                        selected = None
                    if selected and selected.get("name"):
                        return {
                            "pending_tool_calls": [
                                {
                                    "id": "legacy_select_1",
                                    "name": str(selected["name"]),
                                    "arguments": selected.get("arguments") or {},
                                }
                            ]
                        }
                    return {"pending_tool_calls": [], "skip_cloud_synthesis": False}

                hint_tool = _pick_local_tool_hint(state["user_query"])
                if hint_tool == "propose_save_memory":
                    return {
                        "pending_tool_calls": [
                            {
                                "id": "local_mem_1",
                                "name": "propose_save_memory",
                                "arguments": {"category": "PREFERENCE", "content": state["user_query"]},
                            }
                        ]
                    }
                if hint_tool == "calculate_portion_plan":
                    return {
                        "pending_tool_calls": [
                            {
                                "id": "local_portion_1",
                                "name": "calculate_portion_plan",
                                "arguments": {"meal_slot": "下一餐"},
                            }
                        ]
                    }
                try:
                    local_hit = await detect_local_chart_or_food_intent(
                        db,
                        user=user,
                        conditions=conditions,
                        query=state["user_query"],
                        allow_food_card_fallback=not bool(settings.active_agent_api_key),
                    )
                except Exception:
                    local_hit = None
                if local_hit is not None:
                    steps = list(state.get("agent_steps") or [])
                    for idx, st in enumerate(local_hit.get("agent_steps") or []):
                        steps.append({"step_index": len(steps) + 1 + idx, "access_level": ToolAccessLevel.READ.value, **st})
                    if local_hit.get("chart"):
                        await _emit("artifact_chart", {"chart": local_hit["chart"]})
                    return {
                        "agent_steps": steps,
                        "chart": local_hit.get("chart"),
                        "tool_knowledge": local_hit.get("knowledge"),
                        "final_markdown": local_hit["markdown"],
                        "skip_cloud_synthesis": True,
                        "called_cloud": False,
                        "cloud_blocked_reason": "饮食管理 Agent 自主调用本地权威工具生成。",
                        "origin": KnowledgeOrigin.LOCAL_KNOWLEDGE.value,
                        "pending_tool_calls": [],
                    }
                # Defer to existing ai_service.chat (also preserves FakeDoubaoService tests)
                return {"pending_tool_calls": [], "skip_cloud_synthesis": False}

            if step_num >= max_steps:
                return {"pending_tool_calls": []}

            await _emit(
                "status",
                {
                    "stage": "agent_think",
                    "message": "正在规划下一步工具..." if step_num == 0 else f"正在整合工具结果（第 {step_num + 1} 轮）...",
                },
            )
            try:
                res = await asyncio.wait_for(
                    ai_service.complete_with_tools(
                        messages=state["working_messages"],
                        tools=state["tool_schemas"],
                        temperature=0.2,
                        max_tokens=700,
                    ),
                    timeout=TOOL_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                logger.warning("ReAct complete_with_tools failed (%s), falling back", type(exc).__name__)
                local_hit = await detect_local_chart_or_food_intent(
                    db,
                    user=user,
                    conditions=conditions,
                    query=state["user_query"],
                    allow_food_card_fallback=True,
                )
                if local_hit is not None:
                    if local_hit.get("chart"):
                        await _emit("artifact_chart", {"chart": local_hit["chart"]})
                    return {
                        "chart": local_hit.get("chart"),
                        "tool_knowledge": local_hit.get("knowledge"),
                        "final_markdown": local_hit["markdown"],
                        "skip_cloud_synthesis": True,
                        "pending_tool_calls": [],
                    }
                return {"pending_tool_calls": []}

            usage = res.get("usage") or {}
            p_tok = max(int(state.get("prompt_tokens") or 0), int(usage.get("prompt_tokens") or 0))
            c_tok = int(state.get("completion_tokens") or 0) + int(usage.get("completion_tokens") or 0)
            tool_calls = res.get("tool_calls") or []
            seen = set(state.get("seen_calls") or [])
            fresh_calls: List[Dict[str, Any]] = []
            for tc in tool_calls:
                sig = f"{tc['name']}::{json.dumps(tc.get('arguments') or {}, sort_keys=True, ensure_ascii=False)}"
                if sig in seen:
                    continue
                seen.add(sig)
                fresh_calls.append(tc)

            if fresh_calls:
                assistant_msg = {
                    "role": "assistant",
                    "content": res.get("content") or "",
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("arguments") or {}, ensure_ascii=False),
                            },
                        }
                        for tc in fresh_calls
                    ],
                }
                return {
                    "step_count": step_num + 1,
                    "called_cloud": True,
                    "cloud_call_reason": "多步饮食管理 Agent 调度工具并综合分析。",
                    "model_name": res.get("model"),
                    "prompt_tokens": p_tok,
                    "completion_tokens": c_tok,
                    "total_tokens": p_tok + c_tok,
                    "working_messages": [*state["working_messages"], assistant_msg],
                    "pending_tool_calls": fresh_calls,
                    "seen_calls": list(seen),
                }

            # No tool calls requested -> if step_num == 0 & LLM didn't pick any tool on an explicit chart phrase, check local detector
            if step_num == 0:
                try:
                    explicit_local = await detect_local_chart_or_food_intent(
                        db,
                        user=user,
                        conditions=conditions,
                        query=state["user_query"],
                        allow_food_card_fallback=False,
                    )
                except Exception:
                    explicit_local = None
                if explicit_local is not None:
                    steps = list(state.get("agent_steps") or [])
                    for idx, st in enumerate(explicit_local.get("agent_steps") or []):
                        steps.append({"step_index": len(steps) + 1 + idx, "access_level": ToolAccessLevel.READ.value, **st})
                    if explicit_local.get("chart"):
                        await _emit("artifact_chart", {"chart": explicit_local["chart"]})
                    return {
                        "agent_steps": steps,
                        "chart": explicit_local.get("chart"),
                        "tool_knowledge": explicit_local.get("knowledge"),
                        "final_markdown": explicit_local["markdown"],
                        "skip_cloud_synthesis": True,
                        "pending_tool_calls": [],
                    }

            content = (res.get("content") or "").strip()
            return {
                "called_cloud": True,
                "cloud_call_reason": state.get("cloud_call_reason") or "饮食管理 Agent 综合分析生成。",
                "model_name": res.get("model"),
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": p_tok + c_tok,
                "final_markdown": content,
                "skip_cloud_synthesis": bool(content),
                "pending_tool_calls": [],
            }

        async def execute_tools(state: AgentGraphState) -> AgentGraphState:
            calls = state.get("pending_tool_calls") or []
            steps = list(state.get("agent_steps") or [])
            working = list(state.get("working_messages") or [])
            chart = state.get("chart")
            tool_knowledge = state.get("tool_knowledge")
            pending_action = state.get("pending_action")
            intake_draft = state.get("intake_draft")
            final_md = state.get("final_markdown") or ""
            skip_synth = False

            for tc in calls:
                name = str(tc.get("name") or "")
                args = tc.get("arguments") or {}
                tool_meta = agent_tool_registry.get_tool(name)
                access = tool_meta.access_level if tool_meta else ToolAccessLevel.READ
                label = tool_meta.label if tool_meta else name

                step_index = len(steps) + 1
                await _emit(
                    "tool_start",
                    {
                        "step_index": step_index,
                        "tool": name,
                        "label": label,
                        "access_level": access.value,
                        "arguments": args,
                    },
                )
                t0 = time.perf_counter()

                if access == ToolAccessLevel.WRITE_CONFIRM:
                    res = await agent_tool_registry.stage_write_action(
                        db,
                        user=user,
                        conditions=conditions,
                        session_id=session.id if session is not None else None,
                        tool_name=name,
                        arguments=args,
                        user_query=state["user_query"],
                        previous_clarification_context=previous_clarification_context,
                        intake_service=intake_service,
                    )
                    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                    st_entries = res.get("agent_steps") or [{"tool": name, "label": label, "status": "done"}]
                    for st in st_entries:
                        steps.append(
                            {
                                "step_index": len(steps) + 1,
                                "access_level": ToolAccessLevel.WRITE_CONFIRM.value,
                                "latency_ms": latency_ms,
                                "arguments": args,
                                **st,
                            }
                        )
                    await _emit(
                        "tool_result",
                        {
                            "step_index": step_index,
                            "tool": name,
                            "label": label,
                            "status": "done",
                            "latency_ms": latency_ms,
                            "summary": res.get("markdown", "")[:160],
                        },
                    )
                    pending_action = res.get("pending_action") or pending_action
                    intake_draft = res.get("intake_draft") or intake_draft
                    if pending_action is not None:
                        await _emit("action_request", {"pending_action": pending_action})
                    final_md = res.get("markdown") or final_md
                    skip_synth = True
                    break

                try:
                    if _is_real_session():
                        async with db.begin_nested():
                            res = await asyncio.wait_for(
                                agent_tool_registry.execute_read_tool(
                                    db,
                                    user=user,
                                    conditions=conditions,
                                    tool_name=name,
                                    arguments=args,
                                ),
                                timeout=TOOL_TIMEOUT_SECONDS,
                            )
                    else:
                        res = await asyncio.wait_for(
                            agent_tool_registry.execute_read_tool(
                                db,
                                user=user,
                                conditions=conditions,
                                tool_name=name,
                                arguments=args,
                            ),
                            timeout=TOOL_TIMEOUT_SECONDS,
                        )
                except Exception as exc:
                    logger.warning("Agent read tool '%s' failed", name, exc_info=True)
                    res = {
                        "markdown": f"工具 {label} 执行异常：{exc.__class__.__name__}",
                        "agent_steps": [{"tool": name, "label": label, "status": "failed"}],
                    }

                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                if res is None:
                    res = {"markdown": f"未找到工具 {name} 的返回结果。"}

                st_entries = res.get("agent_steps") or [{"tool": name, "label": label, "status": "done"}]
                for st in st_entries:
                    steps.append(
                        {
                            "step_index": len(steps) + 1,
                            "access_level": ToolAccessLevel.READ.value,
                            "latency_ms": latency_ms,
                            "arguments": args,
                            **st,
                        }
                    )
                if res.get("chart") is not None:
                    chart = res["chart"]
                    await _emit("artifact_chart", {"chart": chart})
                if res.get("knowledge") is not None:
                    tool_knowledge = res["knowledge"]

                obs_text = _compact_tool_observation(res)
                await _emit(
                    "tool_result",
                    {
                        "step_index": step_index,
                        "tool": name,
                        "label": label,
                        "status": "done",
                        "latency_ms": latency_ms,
                        "summary": (res.get("markdown") or "")[:160],
                    },
                )
                working.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": obs_text,
                    }
                )
                if not callable(getattr(ai_service, "complete_with_tools", None)) or not settings.active_agent_api_key:
                    final_md = res.get("markdown") or final_md
                    skip_synth = True

            return {
                "agent_steps": steps,
                "working_messages": working,
                "chart": chart,
                "tool_knowledge": tool_knowledge,
                "pending_action": pending_action,
                "intake_draft": intake_draft,
                "final_markdown": final_md,
                "skip_cloud_synthesis": skip_synth,
                "pending_tool_calls": [],
            }

        async def finalize(state: AgentGraphState) -> AgentGraphState:
            if state.get("aborted"):
                return {}

            md = state.get("final_markdown") or ""
            p_tok = int(state.get("prompt_tokens") or 0)
            c_tok = int(state.get("completion_tokens") or 0)
            called_cloud = bool(state.get("called_cloud"))
            cloud_reason = state.get("cloud_call_reason")
            origin = state.get("origin") or KnowledgeOrigin.LOCAL_KNOWLEDGE.value
            model_name = state.get("model_name")

            if state.get("skip_cloud_synthesis") and md:
                if stream:
                    await _emit("delta", {"content": md})
                if c_tok == 0:
                    c_tok = count_tokens(md)
                return {
                    "final_markdown": md,
                    "prompt_tokens": p_tok,
                    "completion_tokens": c_tok,
                    "total_tokens": p_tok + c_tok,
                }

            # Stream via stream_with_usage if available, else fallback to ai_service.chat (FakeDoubaoService compatible)
            usage_out: Dict[str, int] = {}
            parts: List[str] = []
            gen_start = time.perf_counter()
            if stream and settings.active_agent_api_key and callable(getattr(ai_service, "stream_with_usage", None)):
                await _emit("status", {"stage": "model_generate", "message": "正在综合整理饮食管理建议..."})
                called_cloud = True
                cloud_reason = cloud_reason or "多步饮食管理 Agent 综合生成。"
                async for chunk in ai_service.stream_with_usage(
                    state["working_messages"], usage_out=usage_out
                ):
                    if await _check_aborted():
                        break
                    parts.append(chunk)
                    await _emit("delta", {"content": chunk})
                md = "".join(parts)
            elif callable(getattr(ai_service, "chat", None)):
                await _emit("status", {"stage": "model_generate", "message": "正在生成回复..."})
                called_cloud = True
                cloud_reason = cloud_reason or "调用云端补充说明。"
                summary = state.get("summary")
                origin = (
                    KnowledgeOrigin.MIXED.value
                    if summary and summary.origin != KnowledgeOrigin.CLOUD_SUPPLEMENT
                    else KnowledgeOrigin.CLOUD_SUPPLEMENT.value
                )
                hist_for_chat = [
                    m for m in state.get("working_messages", []) if m.get("role") in {"user", "assistant"}
                ]
                res = await ai_service.chat(
                    messages=hist_for_chat,
                    user=user,
                    conditions=list(conditions),
                    stream=stream,
                    local_guardrail=state.get("local_guardrail"),
                    today_intake_context=state.get("today_intake_context"),
                )
                if stream:
                    async for chunk in res:
                        if not chunk:
                            continue
                        if await _check_aborted():
                            break
                        parts.append(chunk)
                        await _emit("delta", {"content": chunk})
                    md = "".join(parts)
                else:
                    md = str(res or "")

            elapsed = max(0.05, time.perf_counter() - gen_start)
            p_tok = max(p_tok, int(usage_out.get("prompt_tokens") or 0))
            c_tok = max(c_tok, int(usage_out.get("completion_tokens") or 0) or count_tokens(md))
            tps = round(c_tok / elapsed, 1) if c_tok > 0 else None
            return {
                "final_markdown": md,
                "called_cloud": called_cloud,
                "cloud_call_reason": cloud_reason,
                "origin": origin,
                "model_name": model_name or settings.main_agent_model if called_cloud else "local_agent",
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": p_tok + c_tok,
                "tokens_per_sec": tps,
            }

        def _route_after_guardrail(state: AgentGraphState) -> str:
            return "finalize" if state.get("skip_cloud_synthesis") else "prepare_context"

        def _route_after_agent_step(state: AgentGraphState) -> str:
            if state.get("pending_tool_calls"):
                return "execute_tools"
            return "finalize"

        def _route_after_tools(state: AgentGraphState) -> str:
            if state.get("skip_cloud_synthesis") or state.get("pending_action") or int(state.get("step_count") or 0) >= MAX_REACT_STEPS:
                return "finalize"
            return "agent_step"

        graph = StateGraph(AgentGraphState)
        graph.add_node("guardrail_check", guardrail_check)
        graph.add_node("prepare_context", prepare_context)
        graph.add_node("agent_step", agent_step)
        graph.add_node("execute_tools", execute_tools)
        graph.add_node("finalize", finalize)

        graph.add_edge(START, "guardrail_check")
        graph.add_conditional_edges("guardrail_check", _route_after_guardrail, {"finalize": "finalize", "prepare_context": "prepare_context"})
        graph.add_edge("prepare_context", "agent_step")
        graph.add_conditional_edges("agent_step", _route_after_agent_step, {"execute_tools": "execute_tools", "finalize": "finalize"})
        graph.add_conditional_edges("execute_tools", _route_after_tools, {"agent_step": "agent_step", "finalize": "finalize"})
        graph.add_edge("finalize", END)

        app_graph = graph.compile()
        final_state = await app_graph.ainvoke(
            {
                "user_query": user_query,
                "request_id": request_id,
                "step_count": 0,
                "max_steps": MAX_REACT_STEPS,
                "agent_steps": [],
                "seen_calls": [],
                "stream_output": stream,
            }
        )

        total_ms = round((time.perf_counter() - started) * 1000, 2)
        p_tok = int(final_state.get("prompt_tokens") or 0)
        c_tok = int(final_state.get("completion_tokens") or 0)
        t_tok = int(final_state.get("total_tokens") or (p_tok + c_tok))
        usage = AgentUsage(
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            context_budget_tokens=settings.chat_context_budget_tokens,
            context_usage_pct=build_usage_pct(p_tok),
            tokens_per_sec=final_state.get("tokens_per_sec"),
            has_rolling_summary=bool(final_state.get("rolling_summary")),
        )
        await _emit("usage", usage.model_dump())

        trace_id = await self._save_trace_safe(
            db,
            request_id=request_id,
            user_id=user.id,
            session_id=session.id if session is not None else None,
            model_name=final_state.get("model_name"),
            steps=final_state.get("agent_steps") or [],
            usage=usage,
            total_ms=total_ms,
            guardrail_triggered=bool(final_state.get("guardrail_locked")),
            status="aborted" if final_state.get("aborted") else "completed",
        )

        return AgentRunResult(
            markdown=final_state.get("final_markdown") or "",
            chart=final_state.get("chart"),
            knowledge=final_state.get("tool_knowledge"),
            agent_steps=final_state.get("agent_steps") or [],
            pending_action=final_state.get("pending_action"),
            intake_draft=final_state.get("intake_draft"),
            usage=usage,
            model_name=final_state.get("model_name"),
            trace_id=trace_id,
            guardrail_triggered=bool(final_state.get("guardrail_locked")),
            called_cloud=bool(final_state.get("called_cloud")),
            cloud_call_reason=final_state.get("cloud_call_reason"),
            cloud_blocked_reason=final_state.get("cloud_blocked_reason"),
            origin=final_state.get("origin") or KnowledgeOrigin.LOCAL_KNOWLEDGE.value,
            fallback_status=final_state.get("fallback_status") or FallbackStatus.LOCAL_COMPLETE.value,
        )

    @staticmethod
    async def _save_trace_safe(
        db: AsyncSession,
        *,
        request_id: str,
        user_id: int,
        session_id: Optional[int],
        model_name: Optional[str],
        steps: List[Dict[str, Any]],
        usage: AgentUsage,
        total_ms: float,
        guardrail_triggered: bool,
        status: str,
    ) -> Optional[int]:
        trace = AgentTrace(
            request_id=request_id,
            user_id=user_id,
            session_id=session_id,
            model_name=model_name,
            steps_json=steps,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            total_ms=total_ms,
            guardrail_triggered=guardrail_triggered,
            status=status,
        )
        if isinstance(db, AsyncSession):
            try:
                async with db.begin_nested():
                    db.add(trace)
                    await db.flush()
                return trace.id
            except SQLAlchemyError:
                logger.warning(
                    "Failed to persist AgentTrace (request_id=%s); savepoint rolled back",
                    request_id,
                    exc_info=True,
                )
                return None

        try:
            db.add(trace)
            await db.flush()
            return getattr(trace, "id", None)
        except Exception:
            logger.debug("Skipping agent_traces persistence on mock/lightweight db", exc_info=True)
            return None


diet_agent_runtime = DietAgentRuntime()
