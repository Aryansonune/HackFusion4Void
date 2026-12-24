"""Strict non-PII allowlisted audit metadata schemas for Phase 4.11 Citizen Communications."""

from typing import Literal

from pydantic import Field

from app.models.audit_log import AuditOutcome
from app.models.communication import (
    CommunicationDeliveryStatus,
    CommunicationLanguage,
    CommunicationStatus,
    CommunicationType,
)
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    CodeIdStr,
    ModelNameStr,
    register_audit_event_schema,
)

AI_COMMUNICATION_GENERATED_ACTION = "AI_COMMUNICATION_GENERATED"
COMMUNICATION_DRAFT_EDITED_ACTION = "COMMUNICATION_DRAFT_EDITED"
COMMUNICATION_SUBMITTED_ACTION = "COMMUNICATION_SUBMITTED"
COMMUNICATION_REVIEWED_ACTION = "COMMUNICATION_REVIEWED"
COMMUNICATION_SEND_ATTEMPTED_ACTION = "COMMUNICATION_SEND_ATTEMPTED"
COMMUNICATION_ACCESS_DENIED_ACTION = "COMMUNICATION_ACCESS_DENIED"


class AiCommunicationGeneratedMetadata(AuditMetadataBase):
    """Non-PII metadata when a citizen communication draft is generated."""

    agent_name: AgentNameStr
    communication_type: CommunicationType
    language: CommunicationLanguage
    status: CommunicationStatus
    fallback_used: bool
    model_name: ModelNameStr | None = None
    outcome_reason: Literal["generated", "deterministic_fallback"]


class CommunicationDraftEditedMetadata(AuditMetadataBase):
    """Non-PII metadata when an authorized officer edits a communication draft."""

    status: CommunicationStatus
    language: CommunicationLanguage
    outcome_reason: Literal["draft_updated"]


class CommunicationSubmittedMetadata(AuditMetadataBase):
    """Non-PII metadata when a communication draft is submitted for review."""

    from_status: CommunicationStatus
    to_status: CommunicationStatus
    outcome_reason: Literal["submitted_for_review"]


class CommunicationReviewedMetadata(AuditMetadataBase):
    """Non-PII metadata when an authorized officer reviews a communication."""

    from_status: CommunicationStatus
    decision: CommunicationStatus
    has_comment: bool
    outcome_reason: Literal["approved", "rejected", "needs_revision"]


class CommunicationSendAttemptedMetadata(AuditMetadataBase):
    """Non-PII metadata when an approved communication is dispatched via delivery provider."""

    delivery_provider: str = Field(min_length=2, max_length=32)
    delivery_status: CommunicationDeliveryStatus
    final_status: CommunicationStatus
    outcome_reason: Literal["mock_delivered", "delivered", "delivery_failed"]


class CommunicationAccessDeniedMetadata(AuditMetadataBase):
    """Non-PII metadata when unauthorized access to citizen communications is blocked."""

    actor_role: str = Field(min_length=2, max_length=32)
    department_id: CodeIdStr | None = None
    outcome_reason: Literal[
        "role_denied",
        "cross_department_denied",
        "sensitive_clearance_required",
        "ownership_denied",
    ]


def _summary_generated(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiCommunicationGeneratedMetadata)
    return (
        f"Citizen communication draft {outcome.value.lower()} "
        f"(type={meta.communication_type.value}, lang={meta.language.value}, fallback={meta.fallback_used})."
    )


def _summary_edited(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, CommunicationDraftEditedMetadata)
    return f"Citizen communication draft edited (status={meta.status.value}, lang={meta.language.value})."


def _summary_submitted(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, CommunicationSubmittedMetadata)
    return f"Citizen communication submitted ({meta.from_status.value} -> {meta.to_status.value})."


def _summary_reviewed(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, CommunicationReviewedMetadata)
    return (
        f"Citizen communication review {outcome.value.lower()} "
        f"({meta.from_status.value} -> {meta.decision.value})."
    )


def _summary_sent(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
    assert isinstance(meta, CommunicationSendAttemptedMetadata)
    return (
        f"Citizen communication send {outcome.value.lower()} "
        f"(provider={meta.delivery_provider}, delivery={meta.delivery_status.value}, status={meta.final_status.value})."
    )


def _summary_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, CommunicationAccessDeniedMetadata)
    return f"Citizen communication access denied (role={meta.actor_role}, reason={meta.outcome_reason})."


def ensure_communication_audit_schemas_registered() -> None:
    """Register strict Phase 4.11 communication audit schemas idempotently."""
    register_audit_event_schema(
        AI_COMMUNICATION_GENERATED_ACTION,
        AiCommunicationGeneratedMetadata,
        summary_builder=_summary_generated,
    )
    register_audit_event_schema(
        COMMUNICATION_DRAFT_EDITED_ACTION,
        CommunicationDraftEditedMetadata,
        summary_builder=_summary_edited,
    )
    register_audit_event_schema(
        COMMUNICATION_SUBMITTED_ACTION,
        CommunicationSubmittedMetadata,
        summary_builder=_summary_submitted,
    )
    register_audit_event_schema(
        COMMUNICATION_REVIEWED_ACTION,
        CommunicationReviewedMetadata,
        summary_builder=_summary_reviewed,
    )
    register_audit_event_schema(
        COMMUNICATION_SEND_ATTEMPTED_ACTION,
        CommunicationSendAttemptedMetadata,
        summary_builder=_summary_sent,
    )
    register_audit_event_schema(
        COMMUNICATION_ACCESS_DENIED_ACTION,
        CommunicationAccessDeniedMetadata,
        summary_builder=_summary_denied,
    )
