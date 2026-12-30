"""Audit trail for Extension 3 department-task actions.

Uses the existing audit framework (strict allowlisted metadata, fixed summaries,
retention classes). Entries are attached to the caller's open transaction so a
task change and its audit record commit or roll back together. The resource is
the grievance (``WORKFLOW``) so the whole task history reads as one timeline.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy.orm import Session

from app.models.audit_log import AuditActorType, AuditResourceType
from app.models.autonomous_routing import CrossDepartmentTask
from app.models.audit_log import AuditOutcome
from app.models.grievance import Grievance
from app.models.user import User, UserRole
from app.schemas.audit import (
    AuditMetadataBase,
    CodeIdStr,
    UUIDStr,
    register_audit_event_schema,
)
from app.services.audit_service import add_success_audit

TASK_CREATED = "TASK_CREATED"
TASK_DEPENDENCY_ADDED = "TASK_DEPENDENCY_ADDED"
TASK_DEPENDENCY_BLOCKED = "TASK_DEPENDENCY_BLOCKED"
TASK_STATUS_CHANGED = "TASK_STATUS_CHANGED"
TASK_TRANSFERRED = "TASK_TRANSFERRED"
TASK_TRANSFER_BLOCKED = "TASK_TRANSFER_BLOCKED"
TASK_OVERDUE_ESCALATED = "TASK_OVERDUE_ESCALATED"
TASK_PLAN_SUGGESTED = "TASK_PLAN_SUGGESTED"
TASK_PLAN_CONFIRMED = "TASK_PLAN_CONFIRMED"
OFFICER_LEVEL_CHANGED = "OFFICER_LEVEL_CHANGED"

TASK_AUDIT_ACTIONS = (
    TASK_CREATED,
    TASK_DEPENDENCY_ADDED,
    TASK_DEPENDENCY_BLOCKED,
    TASK_STATUS_CHANGED,
    TASK_TRANSFERRED,
    TASK_TRANSFER_BLOCKED,
    TASK_OVERDUE_ESCALATED,
    TASK_PLAN_SUGGESTED,
    TASK_PLAN_CONFIRMED,
)

_TaskStatusLiteral = Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]


class TaskWorkflowMetadata(AuditMetadataBase):
    """Non-PII facts about a task action: ids, departments, statuses and a fixed reason."""

    task_id: UUIDStr | None = None
    related_task_id: UUIDStr | None = None
    department_id: CodeIdStr | None = None
    to_department_id: CodeIdStr | None = None
    from_status: _TaskStatusLiteral | None = None
    to_status: _TaskStatusLiteral | None = None
    item_count: int | None = None
    outcome_reason: Literal[
        "task_created",
        "dependency_added",
        "circular_dependency_blocked",
        "status_changed",
        "transferred",
        "circular_handoff_blocked",
        "transfer_limit_reached",
        "overdue_escalated",
        "plan_suggested",
        "plan_confirmed",
    ]


class OfficerLevelChangedMetadata(AuditMetadataBase):
    target_user_id: UUIDStr
    from_level: Literal["duty", "supervisor", "senior"] | None = None
    to_level: Literal["duty", "supervisor", "senior"] | None = None
    outcome_reason: Literal["officer_level_changed"]


def _summary(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, TaskWorkflowMetadata)
    parts = [f"reason={meta.outcome_reason}"]
    if meta.task_id:
        parts.append(f"task={meta.task_id[:8]}")
    if meta.department_id:
        parts.append(f"dept={meta.department_id}")
    if meta.to_department_id:
        parts.append(f"to_dept={meta.to_department_id}")
    if meta.from_status or meta.to_status:
        parts.append(f"status={meta.from_status or 'none'}->{meta.to_status or 'none'}")
    if meta.item_count is not None:
        parts.append(f"items={meta.item_count}")
    return "Department task workflow event (" + ", ".join(parts) + ")."


def _level_summary(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, OfficerLevelChangedMetadata)
    return (
        f"Officer level changed ({meta.from_level or 'none'}->{meta.to_level or 'none'})."
    )


_REGISTERED = False


def ensure_task_audit_schemas_registered() -> None:
    """Idempotently register Extension 3 audit schemas."""
    global _REGISTERED
    if _REGISTERED:
        return
    for action in TASK_AUDIT_ACTIONS:
        register_audit_event_schema(action, TaskWorkflowMetadata, summary_builder=_summary)
    register_audit_event_schema(
        OFFICER_LEVEL_CHANGED, OfficerLevelChangedMetadata, summary_builder=_level_summary
    )
    _REGISTERED = True


def _actor(user: User | None) -> tuple[AuditActorType, str | None]:
    if user is None:
        return AuditActorType.SYSTEM, None
    if user.role == UserRole.ADMIN.value:
        return AuditActorType.ADMIN, user.user_id
    return AuditActorType.OFFICER, user.user_id


def record_task_event(
    db: Session,
    *,
    action: str,
    actor: User | None,
    grievance: Grievance,
    reason: str,
    task: CrossDepartmentTask | None = None,
    related_task_id: str | None = None,
    department_id: str | None = None,
    to_department_id: str | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    item_count: int | None = None,
) -> None:
    """Attach a SUCCESS audit entry for a task action to the open transaction."""
    ensure_task_audit_schemas_registered()
    actor_type, actor_id = _actor(actor)
    add_success_audit(
        db,
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=grievance.grievance_id,
        metadata={
            "task_id": task.subtask_id if task else None,
            "related_task_id": related_task_id,
            "department_id": department_id,
            "to_department_id": to_department_id,
            "from_status": from_status,
            "to_status": to_status,
            "item_count": item_count,
            "outcome_reason": reason,
        },
        policy_sensitive=grievance.policy_sensitive,
        policy_identity_hiding=grievance.policy_identity_hiding,
        has_grievance=True,
    )
