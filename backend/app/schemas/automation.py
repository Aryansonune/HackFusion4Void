"""Pydantic schemas for Phase 4.13 Controlled Workflow Automation."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.automation import (
    ActionProposalStatus,
    AutomationActionType,
    AutomationTaskStatus,
    AutomationTaskType,
)


class EvaluateRulesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    create_tasks: bool = True
    create_proposals: bool = True


class CreateTaskProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_type: AutomationActionType
    task_type: AutomationTaskType = AutomationTaskType.EVIDENCE_FOLLOW_UP
    reason: str = Field(min_length=5, max_length=500)
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ReviewProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    review_comment: str | None = Field(default=None, max_length=500)


class AutomationTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str
    grievance_id: str
    department_id: str | None = None
    assigned_officer_user_id: str | None = None
    is_sensitive: bool
    task_type: AutomationTaskType
    rule_id: str
    rule_version: str
    explanation: str
    priority: str
    status: AutomationTaskStatus
    due_at: datetime | None = None
    idempotency_key: str
    created_by_user_id: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AutomationProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    proposal_id: str
    grievance_id: str
    department_id: str | None = None
    is_sensitive: bool
    action_type: AutomationActionType
    rule_id: str
    rule_version: str
    reason: str
    context: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool
    status: ActionProposalStatus
    idempotency_key: str
    proposed_by_user_id: str
    reviewed_by_user_id: str | None = None
    review_comment: str | None = None
    reviewed_at: datetime | None = None
    executed_by_user_id: str | None = None
    executed_at: datetime | None = None
    execution_outcome: str | None = None
    created_at: datetime
    updated_at: datetime


class RuleEvaluationMatchResponse(BaseModel):
    rule_id: str
    rule_version: str
    preconditions_summary: str
    priority: str
    action_type: AutomationActionType
    task_type: AutomationTaskType
    requires_approval: bool
    reason: str
    idempotency_key: str
    context: dict[str, Any] = Field(default_factory=dict)


class RuleEvaluationResponse(BaseModel):
    grievance_id: str
    matched_rules: list[RuleEvaluationMatchResponse]
    tasks_created: int
    proposals_created: int
    tasks: list[AutomationTaskResponse]
    proposals: list[AutomationProposalResponse]


class AutomationExecutionEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    grievance_id: str
    event_type: str
    rule_id: str | None = None
    rule_version: str | None = None
    proposal_id: str | None = None
    task_id: str | None = None
    actor_user_id: str
    summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = None
    created_at: datetime


class AutomationHistoryResponse(BaseModel):
    grievance_id: str
    events: list[AutomationExecutionEventResponse]
