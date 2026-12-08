"""Structured event, trace, usage, and tool-access contracts for the Diet Agent."""

from __future__ import annotations

import enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ToolAccessLevel(str, enum.Enum):
    READ = "READ"
    WRITE_CONFIRM = "WRITE_CONFIRM"


class AgentStepTrace(BaseModel):
    step_index: int = 1
    tool: str
    label: str
    access_level: ToolAccessLevel = ToolAccessLevel.READ
    arguments: Dict[str, Any] = Field(default_factory=dict)
    status: str = "done"
    latency_ms: float = 0.0
    summary: Optional[str] = None
    detail: Optional[str] = None


class AgentUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    context_budget_tokens: int = 8000
    context_usage_pct: int = 0
    tokens_per_sec: Optional[float] = None
    has_rolling_summary: bool = False


class PendingActionView(BaseModel):
    action_id: str
    tool_name: str
    title: str
    summary: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    status: str = "PENDING"
    result: Optional[Dict[str, Any]] = None


class AgentEvent(BaseModel):
    event: str
    data: Dict[str, Any] = Field(default_factory=dict)


class AgentRunResult(BaseModel):
    markdown: str = ""
    chart: Optional[Dict[str, Any]] = None
    knowledge: Optional[Dict[str, Any]] = None
    agent_steps: List[Dict[str, Any]] = Field(default_factory=list)
    pending_action: Optional[Dict[str, Any]] = None
    intake_draft: Optional[Dict[str, Any]] = None
    usage: AgentUsage = Field(default_factory=AgentUsage)
    model_name: Optional[str] = None
    trace_id: Optional[int] = None
    guardrail_triggered: bool = False
    called_cloud: bool = False
    cloud_call_reason: Optional[str] = None
    cloud_blocked_reason: Optional[str] = None
    origin: str = "LOCAL_KNOWLEDGE"
    fallback_status: str = "LOCAL_COMPLETE"
