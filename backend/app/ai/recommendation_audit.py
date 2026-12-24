"""Strict non-PII allowlisted audit metadata schemas for Phase 4.9 recommendations."""

from typing import Annotated, Literal

from pydantic import Field

from app.models.audit_log import AuditOutcome
from app.models.resolution_recommendation import RecommendationStatus
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    CodeIdStr,
    ConfidenceScore,
    ModelNameStr,
    register_audit_event_schema,
)

AI_RECOMMENDATION_GENERATED_ACTION = "AI_RECOMMENDATION_GENERATED"
AI_RECOMMENDATION_SUBMITTED_ACTION = "AI_RECOMMENDATION_SUBMITTED"
AI_RECOMMENDATION_REVIEWED_ACTION = "AI_RECOMMENDATION_REVIEWED"
AI_RECOMMENDATION_ACCESS_DENIED_ACTION = "AI_RECOMMENDATION_ACCESS_DENIED"
AI_RECOMMENDATION_CITATION_FAILED_ACTION = "AI_RECOMMENDATION_CITATION_FAILED"


class AiRecommendationGeneratedMetadata(AuditMetadataBase):
    """Non-PII metadata when an advisory resolution recommendation is generated."""

    agent_name: AgentNameStr
    retrieval_mode: str = Field(min_length=4, max_length=48)
    status: RecommendationStatus
    retrieved_chunk_count: Annotated[int, Field(ge=0, le=50)]
    cited_chunk_count: Annotated[int, Field(ge=0, le=50)]
    invalid_citations_rejected: Annotated[int, Field(ge=0, le=50)]
    insufficient_evidence: bool
    conflicting_evidence: bool
    confidence: ConfidenceScore
    model_name: ModelNameStr | None = None
    outcome_reason: Literal[
        "generated",
        "insufficient_evidence",
        "gateway_unavailable",
        "citations_rejected",
    ]


class AiRecommendationSubmittedMetadata(AuditMetadataBase):
    """Non-PII metadata when a recommendation moves to PENDING_REVIEW."""

    from_status: RecommendationStatus
    to_status: RecommendationStatus
    outcome_reason: Literal["submitted_for_review"]


class AiRecommendationReviewedMetadata(AuditMetadataBase):
    """Non-PII metadata when an authorized officer reviews a recommendation."""

    from_status: RecommendationStatus
    decision: RecommendationStatus
    has_comment: bool
    outcome_reason: Literal["approved", "rejected", "needs_revision"]


class AiRecommendationAccessDeniedMetadata(AuditMetadataBase):
    """Non-PII metadata when unauthorized access to recommendation workflows is blocked."""

    actor_role: str = Field(min_length=2, max_length=32)
    department_id: CodeIdStr | None = None
    outcome_reason: Literal[
        "cross_department_denied",
        "sensitive_clearance_required",
        "role_denied",
    ]


class AiRecommendationCitationFailedMetadata(AuditMetadataBase):
    """Non-PII metadata when fabricated or unretrieved chunk citations are stripped."""

    agent_name: AgentNameStr
    invalid_citation_count: Annotated[int, Field(ge=1, le=50)]
    valid_citation_count: Annotated[int, Field(ge=0, le=50)]
    outcome_reason: Literal["fabricated_citations_stripped"]


def _summary_generated(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRecommendationGeneratedMetadata)
    return (
        f"Resolution recommendation generation {outcome.value.lower()} "
        f"(status={meta.status.value}, mode={meta.retrieval_mode}, "
        f"cited={meta.cited_chunk_count}, insufficient={meta.insufficient_evidence})."
    )


def _summary_submitted(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRecommendationSubmittedMetadata)
    return (
        f"Resolution recommendation submitted for officer review "
        f"({meta.from_status.value} -> {meta.to_status.value})."
    )


def _summary_reviewed(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRecommendationReviewedMetadata)
    return (
        f"Resolution recommendation review {outcome.value.lower()} "
        f"({meta.from_status.value} -> {meta.decision.value})."
    )


def _summary_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRecommendationAccessDeniedMetadata)
    return (
        f"Resolution recommendation access denied "
        f"(role={meta.actor_role}, reason={meta.outcome_reason})."
    )


def _summary_citation_failed(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRecommendationCitationFailedMetadata)
    return (
        f"Resolution recommendation stripped {meta.invalid_citation_count} "
        f"unretrieved/fabricated citation(s)."
    )


def ensure_recommendation_audit_schemas_registered() -> None:
    """Register strict Phase 4.9 recommendation audit schemas idempotently."""
    register_audit_event_schema(
        AI_RECOMMENDATION_GENERATED_ACTION,
        AiRecommendationGeneratedMetadata,
        summary_builder=_summary_generated,
    )
    register_audit_event_schema(
        AI_RECOMMENDATION_SUBMITTED_ACTION,
        AiRecommendationSubmittedMetadata,
        summary_builder=_summary_submitted,
    )
    register_audit_event_schema(
        AI_RECOMMENDATION_REVIEWED_ACTION,
        AiRecommendationReviewedMetadata,
        summary_builder=_summary_reviewed,
    )
    register_audit_event_schema(
        AI_RECOMMENDATION_ACCESS_DENIED_ACTION,
        AiRecommendationAccessDeniedMetadata,
        summary_builder=_summary_denied,
    )
    register_audit_event_schema(
        AI_RECOMMENDATION_CITATION_FAILED_ACTION,
        AiRecommendationCitationFailedMetadata,
        summary_builder=_summary_citation_failed,
    )
