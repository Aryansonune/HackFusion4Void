"""Non-PII allowlisted audit metadata schemas for Phase 4.14 AI Evaluation."""

from typing import Literal

from app.models.audit_log import AuditOutcome
from app.schemas.audit import (
    AuditMetadataBase,
    register_audit_event_schema,
)

EVALUATION_RUN_EXECUTED_ACTION = "EVALUATION_RUN_EXECUTED"
EVALUATION_ACCESS_DENIED_ACTION = "EVALUATION_ACCESS_DENIED"


class EvaluationRunExecutedMetadata(AuditMetadataBase):
    dataset_version: str
    provider: str
    model_name: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    outcome_reason: Literal["completed"]


class EvaluationAccessDeniedMetadata(AuditMetadataBase):
    actor_role: str
    outcome_reason: Literal["role_not_authorized", "admin_required_for_live_gemini"]


def _sum_eval_run(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, EvaluationRunExecutedMetadata)
    return (
        f"AI evaluation run completed (dataset={meta.dataset_version}, "
        f"provider={meta.provider}, passed={meta.passed_cases}/{meta.total_cases})."
    )


def _sum_eval_denied(meta: AuditMetadataBase, _o: AuditOutcome) -> str:
    assert isinstance(meta, EvaluationAccessDeniedMetadata)
    return f"AI evaluation access denied (role={meta.actor_role}, reason={meta.outcome_reason})."


_REGISTERED = False


def ensure_evaluation_audit_schemas_registered() -> None:
    global _REGISTERED
    if _REGISTERED:
        return
    register_audit_event_schema(
        EVALUATION_RUN_EXECUTED_ACTION,
        EvaluationRunExecutedMetadata,
        summary_builder=_sum_eval_run,
    )
    register_audit_event_schema(
        EVALUATION_ACCESS_DENIED_ACTION,
        EvaluationAccessDeniedMetadata,
        summary_builder=_sum_eval_denied,
    )
    _REGISTERED = True
