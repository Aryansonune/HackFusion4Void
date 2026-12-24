"""Strict non-PII allowlisted audit metadata schemas for Phase 4.13 automation."""

from typing import Literal

from app.models.audit_log import AuditOutcome
from app.models.automation import ActionProposalStatus, AutomationActionType
from app.schemas.audit import (
    AuditMetadataBase,
    CodeIdStr,
    register_audit_event_schema,
)

AUTOMATION_RULES_EVALUATED_ACTION = "AUTOMATION_RULES_EVALUATED"
AUTOMATION_TASK_CREATED_ACTION = "AUTOMATION_TASK_CREATED"
AUTOMATION_PROPOSAL_CREATED_ACTION = "AUTOMATION_PROPOSAL_CREATED"
AUTOMATION_PROPOSAL_REVIEWED_ACTION = "AUTOMATION_PROPOSAL_REVIEWED"
AUTOMATION_PROPOSAL_EXECUTED_ACTION = "AUTOMATION_PROPOSAL_EXECUTED"
AUTOMATION_PROPOSAL_FAILED_ACTION = "AUTOMATION_PROPOSAL_FAILED"
AUTOMATION_ACCESS_DENIED_ACTION = "AUTOMATION_ACCESS_DENIED"


class AutomationRulesEvaluatedMetadata(AuditMetadataBase):
    department_id: CodeIdStr | None = None
    matched_rules_count: int
    tasks_created_count: int
    proposals_created_count: int
    outcome_reason: Literal["evaluated"]


class AutomationTaskCreatedMetadata(AuditMetadataBase):
    rule_id: str
    rule_version: str
    priority: str
    outcome_reason: Literal["task_created"]


class AutomationProposalCreatedMetadata(AuditMetadataBase):
    action_type: AutomationActionType
    rule_id: str
    rule_version: str
    requires_approval: bool
    outcome_reason: Literal["proposal_created"]


class AutomationProposalReviewedMetadata(AuditMetadataBase):
    action_type: AutomationActionType
    decision: ActionProposalStatus
    outcome_reason: Literal["approved", "rejected"]


class AutomationProposalExecutedMetadata(AuditMetadataBase):
    action_type: AutomationActionType
    final_status: ActionProposalStatus
    outcome_reason: Literal["executed"]


class AutomationProposalFailedMetadata(AuditMetadataBase):
    action_type: AutomationActionType
    error_code: str
    outcome_reason: Literal["execution_failed"]


class AutomationAccessDeniedMetadata(AuditMetadataBase):
    actor_role: str
    department_id: CodeIdStr | None = None
    outcome_reason: Literal[
        "role_not_authorized",
        "cross_department_denied",
        "sensitive_clearance_required",
    ]


def _sum_eval(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationRulesEvaluatedMetadata)
    return (
        f"Automation rules evaluated (matched={meta.matched_rules_count}, "
        f"tasks={meta.tasks_created_count}, proposals={meta.proposals_created_count})."
    )


def _sum_task(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationTaskCreatedMetadata)
    return f"Automation task created by {meta.rule_id}@{meta.rule_version} (priority={meta.priority})."


def _sum_prop_created(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationProposalCreatedMetadata)
    return f"Automation action proposal created ({meta.action_type.value}, rule={meta.rule_id})."


def _sum_prop_reviewed(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationProposalReviewedMetadata)
    return f"Automation proposal {meta.decision.value.lower()} ({meta.action_type.value})."


def _sum_prop_executed(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationProposalExecutedMetadata)
    return f"Automation proposal executed ({meta.action_type.value} -> {meta.final_status.value})."


def _sum_prop_failed(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationProposalFailedMetadata)
    return f"Automation proposal execution failed ({meta.action_type.value}, code={meta.error_code})."


def _sum_denied(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, AutomationAccessDeniedMetadata)
    return f"Automation access denied (role={meta.actor_role}, reason={meta.outcome_reason})."


_REGISTERED = False


def ensure_automation_audit_schemas_registered() -> None:
    """Idempotently register Phase 4.13 automation audit schemas."""
    global _REGISTERED
    if _REGISTERED:
        return
    register_audit_event_schema(
        AUTOMATION_RULES_EVALUATED_ACTION,
        AutomationRulesEvaluatedMetadata,
        summary_builder=_sum_eval,
    )
    register_audit_event_schema(
        AUTOMATION_TASK_CREATED_ACTION,
        AutomationTaskCreatedMetadata,
        summary_builder=_sum_task,
    )
    register_audit_event_schema(
        AUTOMATION_PROPOSAL_CREATED_ACTION,
        AutomationProposalCreatedMetadata,
        summary_builder=_sum_prop_created,
    )
    register_audit_event_schema(
        AUTOMATION_PROPOSAL_REVIEWED_ACTION,
        AutomationProposalReviewedMetadata,
        summary_builder=_sum_prop_reviewed,
    )
    register_audit_event_schema(
        AUTOMATION_PROPOSAL_EXECUTED_ACTION,
        AutomationProposalExecutedMetadata,
        summary_builder=_sum_prop_executed,
    )
    register_audit_event_schema(
        AUTOMATION_PROPOSAL_FAILED_ACTION,
        AutomationProposalFailedMetadata,
        summary_builder=_sum_prop_failed,
    )
    register_audit_event_schema(
        AUTOMATION_ACCESS_DENIED_ACTION,
        AutomationAccessDeniedMetadata,
        summary_builder=_sum_denied,
    )
    _REGISTERED = True
