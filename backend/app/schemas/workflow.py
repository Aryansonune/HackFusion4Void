"""Pydantic request and response schemas for Phase 4.12 LangGraph workflow APIs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StartWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["en", "hi", "mr"] = "en"
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ResumeWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["APPROVED", "REJECTED", "PROCEED_WITH_WARNINGS"] = "APPROVED"
    notes: str | None = Field(default=None, max_length=500)


class CancelWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class WorkflowRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workflow_run_id: str
    grievance_id: str
    initiated_by_user_id: str
    department_id: str | None = None
    is_sensitive: bool
    workflow_status: str
    current_stage: str
    pending_human_approval: str | None = None
    completed_stages: list[str]
    warnings: list[str] = Field(default_factory=list)
    failed_stage: str | None = None
    retry_count: int
    error_code: str | None = None
    safe_error_message: str | None = None
    recommendation_id: str | None = None
    communication_id: str | None = None
    state_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    grievance_resolved_by_workflow: bool = False


class WorkflowStageEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    workflow_run_id: str
    stage_name: str
    stage_status: str
    actor_user_id: str | None = None
    attempt_number: int
    summary: str
    error_code: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = None
    started_at: datetime
    ended_at: datetime | None = None


class WorkflowHistoryResponse(BaseModel):
    workflow_run_id: str
    grievance_id: str
    workflow_status: str
    events: list[WorkflowStageEventResponse]
