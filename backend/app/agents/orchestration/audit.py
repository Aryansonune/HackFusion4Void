"""Strict non-PII allowlisted audit metadata schemas for Phase 4.12 LangGraph workflows."""

from typing import Literal

from app.models.audit_log import AuditOutcome
from app.models.workflow import WorkflowStatus
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    CodeIdStr,
    register_audit_event_schema,
)

WORKFLOW_ORCHESTRATION_STARTED_ACTION = "WORKFLOW_ORCHESTRATION_STARTED"
WORKFLOW_ORCHESTRATION_PAUSED_ACTION = "WORKFLOW_ORCHESTRATION_PAUSED"
WORKFLOW_ORCHESTRATION_RESUMED_ACTION = "WORKFLOW_ORCHESTRATION_RESUMED"
WORKFLOW_ORCHESTRATION_COMPLETED_ACTION = "WORKFLOW_ORCHESTRATION_COMPLETED"
WORKFLOW_ORCHESTRATION_FAILED_ACTION = "WORKFLOW_ORCHESTRATION_FAILED"
WORKFLOW_ORCHESTRATION_CANCELLED_ACTION = "WORKFLOW_ORCHESTRATION_CANCELLED"
WORKFLOW_ACCESS_DENIED_ACTION = "WORKFLOW_ACCESS_DENIED"


class WorkflowStartedMetadata(AuditMetadataBase):
    agent_name: AgentNameStr
    department_id: CodeIdStr | None = None
    workflow_status: WorkflowStatus
    outcome_reason: Literal["started", "idempotent_replay"]


class WorkflowPausedMetadata(AuditMetadataBase):
    agent_name: AgentNameStr
    pending_human_approval: str
    current_stage: str
    outcome_reason: Literal["human_approval_required"]


class WorkflowResumedMetadata(AuditMetadataBase):
    agent_name: AgentNameStr
    action: str
    workflow_status: WorkflowStatus
    outcome_reason: Literal["resumed_by_human"]


class WorkflowCompletedMetadata(AuditMetadataBase):
    agent_name: AgentNameStr
    workflow_status: WorkflowStatus
    warnings_count: int
    outcome_reason: Literal["completed", "completed_with_warnings"]


class WorkflowFailedMetadata(AuditMetadataBase):
    agent_name: AgentNameStr
    failed_stage: str | None = None
    error_code: str | None = None
    outcome_reason: Literal["stage_failed"]


class WorkflowCancelledMetadata(AuditMetadataBase):
    actor_role: str
    previous_status: WorkflowStatus
    outcome_reason: Literal["cancelled_by_officer"]


class WorkflowAccessDeniedMetadata(AuditMetadataBase):
    actor_role: str
    department_id: CodeIdStr | None = None
    outcome_reason: Literal[
        "role_not_authorized",
        "cross_department_denied",
        "sensitive_clearance_required",
    ]


def _summary_started(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowStartedMetadata)
    return f"Workflow orchestration started (dept={meta.department_id}, status={meta.workflow_status.value})."


def _summary_paused(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowPausedMetadata)
    return f"Workflow orchestration paused at {meta.pending_human_approval} ({meta.current_stage})."


def _summary_resumed(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowResumedMetadata)
    return f"Workflow orchestration resumed (action={meta.action}, status={meta.workflow_status.value})."


def _summary_completed(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowCompletedMetadata)
    return f"Workflow orchestration completed (status={meta.workflow_status.value}, warnings={meta.warnings_count})."


def _summary_failed(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowFailedMetadata)
    return f"Workflow orchestration failed (stage={meta.failed_stage}, code={meta.error_code})."


def _summary_cancelled(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowCancelledMetadata)
    return f"Workflow orchestration cancelled by {meta.actor_role} from {meta.previous_status.value}."


def _summary_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, WorkflowAccessDeniedMetadata)
    return f"Workflow access denied (role={meta.actor_role}, reason={meta.outcome_reason})."


_REGISTERED = False


def ensure_workflow_audit_schemas_registered() -> None:
    """Idempotently register Phase 4.12 workflow audit metadata schemas."""
    global _REGISTERED
    if _REGISTERED:
        return
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_STARTED_ACTION,
        WorkflowStartedMetadata,
        summary_builder=_summary_started,
    )
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_PAUSED_ACTION,
        WorkflowPausedMetadata,
        summary_builder=_summary_paused,
    )
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_RESUMED_ACTION,
        WorkflowResumedMetadata,
        summary_builder=_summary_resumed,
    )
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_COMPLETED_ACTION,
        WorkflowCompletedMetadata,
        summary_builder=_summary_completed,
    )
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_FAILED_ACTION,
        WorkflowFailedMetadata,
        summary_builder=_summary_failed,
    )
    register_audit_event_schema(
        WORKFLOW_ORCHESTRATION_CANCELLED_ACTION,
        WorkflowCancelledMetadata,
        summary_builder=_summary_cancelled,
    )
    register_audit_event_schema(
        WORKFLOW_ACCESS_DENIED_ACTION,
        WorkflowAccessDeniedMetadata,
        summary_builder=_summary_denied,
    )
    _REGISTERED = True
