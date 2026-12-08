"""Token metering (tiktoken) and rolling context compaction for Agent sessions."""

from __future__ import annotations

from functools import lru_cache
import math
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.chat import ChatMessage, ChatSession, MessageRole

KEEP_RECENT_MESSAGES = 6
COMPACTION_TRIGGER_PCT = 65


@lru_cache(maxsize=1)
def _get_encoding():
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def count_tokens(text: Optional[str]) -> int:
    """Count BPE tokens with tiktoken, falling back safely if offline cache is missing."""
    raw = (text or "").strip()
    if not raw:
        return 0
    enc = _get_encoding()
    if enc is not None:
        try:
            return len(enc.encode(raw))
        except Exception:
            pass
    # Heuristic fallback when tiktoken encoding blob is unavailable offline
    return max(1, math.ceil(len(raw) * 0.75))


def count_messages_tokens(messages: Sequence[Dict[str, Any]]) -> int:
    """Estimate total OpenAI-format prompt tokens across role/content dicts."""
    total = 3
    for msg in messages:
        total += 4
        total += count_tokens(str(msg.get("content") or ""))
        if msg.get("tool_calls"):
            total += count_tokens(str(msg.get("tool_calls")))
    return total


def build_usage_pct(prompt_tokens: int, budget_tokens: Optional[int] = None) -> int:
    budget = max(1000, budget_tokens or settings.chat_context_budget_tokens or 8000)
    if prompt_tokens <= 0:
        return 0
    return min(99, max(2, round((prompt_tokens / budget) * 100)))


def _summarize_messages_deterministically(
    existing_summary: Optional[str],
    older_messages: Sequence[ChatMessage],
) -> str:
    bullets: List[str] = []
    if existing_summary:
        bullets.append(existing_summary.strip())
    for msg in older_messages:
        role_tag = "用户" if msg.role == MessageRole.USER else "Agent"
        snippet = " ".join((msg.content or "").split())
        if len(snippet) > 90:
            snippet = snippet[:87] + "..."
        if snippet:
            bullets.append(f"- [{role_tag}] {snippet}")
    combined = "\n".join(bullets)
    if len(combined) > 1400:
        # Keep existing head context + latest bullets within bound
        lines = combined.splitlines()
        combined = "\n".join(lines[-10:])
    return combined[:1500]


async def compact_session_if_needed(
    db: AsyncSession,
    session: Optional[ChatSession],
    history: Sequence[ChatMessage],
    *,
    ai_service: Any = None,
    budget_tokens: Optional[int] = None,
) -> Optional[str]:
    """Roll older conversation messages into `ChatSession.rolling_summary` when over threshold."""
    if session is None or len(history) <= KEEP_RECENT_MESSAGES:
        return getattr(session, "rolling_summary", None) if session is not None else None

    until_id = getattr(session, "summary_until_message_id", None) or 0
    history_dicts = [{"role": m.role.value, "content": m.content or ""} for m in history]
    hist_tokens = count_messages_tokens(history_dicts)
    budget = budget_tokens or settings.chat_context_budget_tokens or 8000

    should_compact = len(history) > KEEP_RECENT_MESSAGES + 2 or (hist_tokens / budget) * 100 >= COMPACTION_TRIGGER_PCT
    if not should_compact:
        return session.rolling_summary

    older = [m for m in history[:-KEEP_RECENT_MESSAGES] if (getattr(m, "id", 0) or 0) > until_id]
    if not older:
        return session.rolling_summary

    new_summary: Optional[str] = None
    if ai_service is not None and settings.active_agent_api_key and hasattr(ai_service, "generate_text"):
        try:
            transcript = "\n".join(
                f"{'用户' if m.role == MessageRole.USER else '助手'}: {(m.content or '')[:220]}"
                for m in older
            )
            prompt_msgs = [
                {
                    "role": "system",
                    "content": "你是对话记忆压缩器。请把已有摘要和新增对话合并为不超过260字的中文要点，保留具体食材、忌口、偏好与数值结论。",
                },
                {
                    "role": "user",
                    "content": f"已有摘要：{session.rolling_summary or '无'}\n\n新增历史：\n{transcript}",
                },
            ]
            candidate = await ai_service.generate_text(prompt_msgs, temperature=0.1, max_tokens=280)
            if candidate and not candidate.startswith("AI ") and not candidate.startswith("抱歉"):
                new_summary = candidate.strip()[:1500]
        except Exception:
            new_summary = None

    if not new_summary:
        new_summary = _summarize_messages_deterministically(session.rolling_summary, older)

    session.rolling_summary = new_summary
    last_id = getattr(older[-1], "id", None)
    if last_id:
        session.summary_until_message_id = last_id
    await db.flush()
    return session.rolling_summary


def select_context_window(
    session: Optional[ChatSession],
    history: Sequence[ChatMessage],
) -> tuple[Optional[str], List[ChatMessage]]:
    """Return active rolling summary plus uncompacted recent messages."""
    summary = getattr(session, "rolling_summary", None) if session is not None else None
    until_id = getattr(session, "summary_until_message_id", None) or 0
    if until_id:
        recent = [m for m in history if (getattr(m, "id", 0) or 0) > until_id]
        if not recent and history:
            recent = list(history[-KEEP_RECENT_MESSAGES:])
    else:
        recent = list(history[-KEEP_RECENT_MESSAGES:])
    return summary, recent
