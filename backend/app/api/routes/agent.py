"""API endpoints for HITL pending actions, long-term dietary memories, and Agent execution traces."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models.agent import AgentPendingAction, AgentTrace, PendingActionStatus, UserMemory
from app.services.agent.memory import CATEGORY_LABELS, delete_user_memory, list_active_memories
from app.services.agent.registry import agent_tool_registry

router = APIRouter(prefix="/agent", tags=["饮食管理Agent"])


class ActionResolveResponse(BaseModel):
    action_id: str
    status: str
    tool_name: str
    title: str
    result: dict[str, Any]


class UserMemoryResponse(BaseModel):
    id: int
    category: str
    category_label: str
    memory_key: str
    content: str
    confidence: float
    updated_at: Optional[datetime] = None


class AgentTraceResponse(BaseModel):
    id: int
    request_id: str
    session_id: Optional[int] = None
    model_name: Optional[str] = None
    steps: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    total_ms: float
    guardrail_triggered: bool
    status: str
    created_at: Optional[datetime] = None


@router.post("/actions/{action_id}/confirm", response_model=ActionResolveResponse)
async def confirm_agent_action(action_id: str, current_user: CurrentUser, db: DbSession):
    """Confirm and commit a staged HITL Agent write action."""
    action = (
        await db.execute(
            select(AgentPendingAction).where(
                AgentPendingAction.id == action_id,
                AgentPendingAction.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="待确认操作不存在")

    try:
        result = await agent_tool_registry.commit_pending_action(
            db, user=current_user, action=action
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return ActionResolveResponse(
        action_id=action.id,
        status=action.status.value,
        tool_name=action.tool_name,
        title=action.title,
        result=result,
    )


@router.post("/actions/{action_id}/reject", response_model=ActionResolveResponse)
async def reject_agent_action(action_id: str, current_user: CurrentUser, db: DbSession):
    """Cancel a staged HITL Agent write action."""
    action = (
        await db.execute(
            select(AgentPendingAction).where(
                AgentPendingAction.id == action_id,
                AgentPendingAction.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="待确认操作不存在")

    if action.status == PendingActionStatus.PENDING:
        action.status = PendingActionStatus.REJECTED
        action.result_json = {"message": "用户已取消该操作"}
        action.resolved_at = datetime.now(timezone.utc)
        await db.flush()

    return ActionResolveResponse(
        action_id=action.id,
        status=action.status.value,
        tool_name=action.tool_name,
        title=action.title,
        result=action.result_json or {"message": "已取消"},
    )


@router.get("/memories", response_model=List[UserMemoryResponse])
async def list_agent_memories(current_user: CurrentUser, db: DbSession):
    """List user's active cross-session dietary preference memories."""
    rows = await list_active_memories(db, current_user.id, limit=30)
    return [
        UserMemoryResponse(
            id=row.id,
            category=row.category.value if hasattr(row.category, "value") else str(row.category),
            category_label=CATEGORY_LABELS.get(
                row.category.value if hasattr(row.category, "value") else str(row.category),
                "偏好",
            ),
            memory_key=row.memory_key,
            content=row.content,
            confidence=row.confidence,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.delete("/memories/{memory_id}")
async def remove_agent_memory(memory_id: int, current_user: CurrentUser, db: DbSession):
    """Delete a saved user memory entry."""
    deleted = await delete_user_memory(db, current_user.id, memory_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="记忆条目不存在")
    return {"success": True, "id": memory_id}


@router.get("/traces", response_model=List[AgentTraceResponse])
async def list_agent_traces(
    current_user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=20, ge=1, le=50),
):
    """Inspect recent multi-step Agent execution traces for observability."""
    rows = (
        await db.execute(
            select(AgentTrace)
            .where(AgentTrace.user_id == current_user.id)
            .order_by(AgentTrace.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        AgentTraceResponse(
            id=row.id,
            request_id=row.request_id,
            session_id=row.session_id,
            model_name=row.model_name,
            steps=row.steps_json or [],
            prompt_tokens=row.prompt_tokens,
            completion_tokens=row.completion_tokens,
            total_tokens=row.total_tokens,
            total_ms=row.total_ms,
            guardrail_triggered=row.guardrail_triggered,
            status=row.status,
            created_at=row.created_at,
        )
        for row in rows
    ]
