"""Strict allowlisted PII-safe audit schemas for Phase 4.4 Knowledge Base & RAG."""

from typing import Annotated, Literal

from pydantic import Field

from app.models.audit_log import AuditOutcome
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    CodeIdStr,
    register_audit_event_schema,
)

AI_KB_DOCUMENT_INGESTED_ACTION = "AI_KB_DOCUMENT_INGESTED"
AI_RAG_CITATION_VALIDATION_FAILED_ACTION = "AI_RAG_CITATION_VALIDATION_FAILED"
AI_RAG_ACCESS_DENIED_ACTION = "AI_RAG_ACCESS_DENIED"


class AiKbDocumentIngestedMetadata(AuditMetadataBase):
    """Non-PII metadata when an admin creates, ingests, or supersedes a KB document."""

    source_key: str = Field(min_length=2, max_length=128)
    version: Annotated[int, Field(ge=1, le=10000)]
    chunk_count: Annotated[int, Field(ge=0, le=10000)]
    superseded_versions: Annotated[int, Field(ge=0, le=1000)]
    is_synthetic: bool
    idempotent_skip: bool
    department_id: CodeIdStr | None = None
    category_id: CodeIdStr | None = None
    outcome_reason: Literal["ingested", "idempotent_skip", "superseded_and_ingested"]


class AiRagCitationValidationFailedMetadata(AuditMetadataBase):
    """Non-PII metadata when LLM returns unverified or fabricated citation IDs."""

    agent_name: AgentNameStr
    invalid_citation_count: Annotated[int, Field(ge=1, le=100)]
    valid_citation_count: Annotated[int, Field(ge=0, le=100)]
    outcome_reason: Literal["fabricated_citations_stripped"]


class AiRagAccessDeniedMetadata(AuditMetadataBase):
    """Non-PII metadata when a caller is denied KB/RAG access."""

    actor_role: str = Field(min_length=2, max_length=32)
    department_id: CodeIdStr | None = None
    outcome_reason: Literal["role_denied", "cross_department_denied"]


def _summary_kb_ingested(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiKbDocumentIngestedMetadata)
    return (
        f"KB document processed (source_key={meta.source_key}, v{meta.version}, "
        f"chunks={meta.chunk_count}, superseded={meta.superseded_versions}, "
        f"skip={meta.idempotent_skip})."
    )


def _summary_citation_failed(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRagCitationValidationFailedMetadata)
    return (
        f"RAG citation validation stripped {meta.invalid_citation_count} unverified citation(s) "
        f"({meta.valid_citation_count} valid retained)."
    )


def _summary_access_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, AiRagAccessDeniedMetadata)
    return f"KB/RAG access denied (role={meta.actor_role}, reason={meta.outcome_reason})."


def ensure_rag_audit_schemas_registered() -> None:
    """Register strict Phase 4.4 RAG/KB audit metadata schemas idempotently."""
    register_audit_event_schema(
        AI_KB_DOCUMENT_INGESTED_ACTION,
        AiKbDocumentIngestedMetadata,
        summary_builder=_summary_kb_ingested,
    )
    register_audit_event_schema(
        AI_RAG_CITATION_VALIDATION_FAILED_ACTION,
        AiRagCitationValidationFailedMetadata,
        summary_builder=_summary_citation_failed,
    )
    register_audit_event_schema(
        AI_RAG_ACCESS_DENIED_ACTION,
        AiRagAccessDeniedMetadata,
        summary_builder=_summary_access_denied,
    )


ensure_rag_audit_schemas_registered()
