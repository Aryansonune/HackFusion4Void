"""Strict allowlisted audit metadata schemas and helpers for Phase 4.3 triage."""

from typing import Annotated, Literal

from pydantic import Field

from app.ai.triage_contracts import TriagePriority, TriageReviewStatus
from app.models.audit_log import AuditOutcome
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    CodeIdStr,
    ConfidenceScore,
    ModelNameStr,
    register_audit_event_schema,
)

AI_TRIAGE_REQUESTED_ACTION = "AI_TRIAGE_REQUESTED"
AI_TRIAGE_GUARDRAIL_APPLIED_ACTION = "AI_TRIAGE_GUARDRAIL_APPLIED"
AI_TRIAGE_REVIEW_REQUIRED_ACTION = "AI_TRIAGE_REVIEW_REQUIRED"
AI_TRIAGE_REVIEWED_ACTION = "AI_TRIAGE_REVIEWED"


class AiTriageRequestedMetadata(AuditMetadataBase):
    """Non-PII metadata when triage is requested for a grievance."""

    agent_name: AgentNameStr
    grievance_status: str = Field(min_length=2, max_length=32)
    policy_sensitive: bool
    policy_identity_hiding: bool
    fallback_used: bool
    outcome_reason: Literal["triage_completed", "triage_fallback", "triage_denied"]


class AiTriageGuardrailAppliedMetadata(AuditMetadataBase):
    """Non-PII metadata when deterministic policy guardrails adjust or constrain triage."""

    agent_name: AgentNameStr
    effective_category_id: CodeIdStr
    effective_department_id: CodeIdStr
    ai_priority: TriagePriority
    effective_priority: TriagePriority
    confidence: ConfidenceScore
    fallback_used: bool
    reason_count: Annotated[int, Field(ge=0, le=20)]
    outcome_reason: Literal["guardrail_enforced", "fallback_applied"]


class AiTriageReviewRequiredMetadata(AuditMetadataBase):
    """Non-PII metadata when triage requires mandatory human review."""

    agent_name: AgentNameStr
    effective_priority: TriagePriority
    confidence: ConfidenceScore
    reason_count: Annotated[int, Field(ge=1, le=20)]
    outcome_reason: Literal["human_review_required"]


class AiTriageReviewedMetadata(AuditMetadataBase):
    """Non-PII metadata when an authorized admin accepts, modifies, or rejects triage."""

    review_status: TriageReviewStatus
    effective_department_id: CodeIdStr
    effective_priority: TriagePriority
    department_changed: bool
    priority_changed: bool
    outcome_reason: Literal["accepted", "modified", "rejected", "review_denied"]
    model_name: ModelNameStr | None = None


def _summary_requested(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiTriageRequestedMetadata)
    return (
        f"Triage request {outcome.value.lower()} "
        f"(status={meta.grievance_status}, fallback={meta.fallback_used}, reason={meta.outcome_reason})."
    )


def _summary_guardrail(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiTriageGuardrailAppliedMetadata)
    return (
        f"Triage deterministic guardrail enforced "
        f"(category={meta.effective_category_id}, dept={meta.effective_department_id}, "
        f"priority={meta.effective_priority.value}, reasons={meta.reason_count})."
    )


def _summary_review_required(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiTriageReviewRequiredMetadata)
    return (
        f"Triage flagged for mandatory human review "
        f"(priority={meta.effective_priority.value}, reasons={meta.reason_count})."
    )


def _summary_reviewed(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiTriageReviewedMetadata)
    return (
        f"Triage recommendation review {outcome.value.lower()} "
        f"(decision={meta.review_status.value}, dept={meta.effective_department_id}, "
        f"priority={meta.effective_priority.value})."
    )


def ensure_triage_audit_schemas_registered() -> None:
    """Register strict Phase 4.3 triage audit metadata schemas idempotently."""
    register_audit_event_schema(
        AI_TRIAGE_REQUESTED_ACTION,
        AiTriageRequestedMetadata,
        summary_builder=_summary_requested,
    )
    register_audit_event_schema(
        AI_TRIAGE_GUARDRAIL_APPLIED_ACTION,
        AiTriageGuardrailAppliedMetadata,
        summary_builder=_summary_guardrail,
    )
    register_audit_event_schema(
        AI_TRIAGE_REVIEW_REQUIRED_ACTION,
        AiTriageReviewRequiredMetadata,
        summary_builder=_summary_review_required,
    )
    register_audit_event_schema(
        AI_TRIAGE_REVIEWED_ACTION,
        AiTriageReviewedMetadata,
        summary_builder=_summary_reviewed,
    )


ensure_triage_audit_schemas_registered()
