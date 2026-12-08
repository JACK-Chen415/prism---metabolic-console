"""ORM models for Agent memory, HITL pending actions, and execution traces."""

from __future__ import annotations

from datetime import datetime
import enum
from typing import Any, Optional

from sqlalchemy import Boolean, Enum as SQLEnum, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UTCDateTime, database_timestamp


class MemoryCategory(str, enum.Enum):
    PREFERENCE = "PREFERENCE"
    DISLIKE = "DISLIKE"
    HABIT = "HABIT"
    GOAL = "GOAL"
    CLINICAL_NOTE = "CLINICAL_NOTE"


class PendingActionStatus(str, enum.Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class UserMemory(Base):
    """Cross-session user diet preferences and long-term memories."""

    __tablename__ = "user_memories"
    __table_args__ = (
        UniqueConstraint("user_id", "memory_key", name="uq_user_memories_user_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[MemoryCategory] = mapped_column(
        SQLEnum(
            MemoryCategory,
            name="memorycategory",
            values_callable=lambda cls: [item.value for item in cls],
        ),
        default=MemoryCategory.PREFERENCE,
        server_default=MemoryCategory.PREFERENCE.value,
        nullable=False,
    )
    memory_key: Mapped[str] = mapped_column(String(120), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.9, server_default="0.9", nullable=False)
    source_session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=database_timestamp)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=database_timestamp, onupdate=database_timestamp
    )


class AgentPendingAction(Base):
    """Persisted Human-in-the-Loop (HITL) write action awaiting user confirmation."""

    __tablename__ = "agent_pending_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    message_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[PendingActionStatus] = mapped_column(
        SQLEnum(
            PendingActionStatus,
            name="pendingactionstatus",
            values_callable=lambda cls: [item.value for item in cls],
        ),
        default=PendingActionStatus.PENDING,
        server_default=PendingActionStatus.PENDING.value,
        index=True,
        nullable=False,
    )
    result_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=database_timestamp)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime(), nullable=True)


class AgentTrace(Base):
    """Per-turn Agent multi-step execution & token observability trace."""

    __tablename__ = "agent_traces"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    message_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    model_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    steps_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    total_ms: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    guardrail_triggered: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="completed", server_default="completed", nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=database_timestamp)
