"""Strictly typed Pydantic v2 contracts for Phase 4.9 Grounded Resolution Recommendation Agent."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.rag_contracts import RetrievalMode


class EvidenceGapSummary(BaseModel):
    """Structured evidence gaps distinguishing missing facts, documents, and contradictions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    missing_information: list[str] = Field(default_factory=list, max_length=10)
    missing_documents: list[str] = Field(default_factory=list, max_length=10)
    unverified_claims: list[str] = Field(default_factory=list, max_length=10)
    contradictory_notes: list[str] = Field(default_factory=list, max_length=10)
    officer_questions: list[str] = Field(default_factory=list, max_length=10)


class AlternativeActionOption(BaseModel):
    """Alternative officer-reviewable course of action with trade-offs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: str = Field(min_length=3, max_length=300)
    when_appropriate: str = Field(min_length=3, max_length=300)
    trade_off: str = Field(min_length=3, max_length=300)


class RecommendationModelOutput(BaseModel):
    """Strict structured output returned by LLMGateway for grounded resolution recommendations.

    Every recommendation is advisory only and must NEVER be presented as verified fact
    or trigger autonomous grievance lifecycle changes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    recommended_next_action: str = Field(min_length=5, max_length=500)
    explanation: str = Field(min_length=10, max_length=2500)
    cited_chunk_ids: list[str] = Field(default_factory=list, max_length=12)
    sop_references: list[str] = Field(default_factory=list, max_length=12)
    supporting_evidence: list[str] = Field(default_factory=list, max_length=12)
    evidence_gaps: EvidenceGapSummary = Field(default_factory=EvidenceGapSummary)
    facts: list[str] = Field(default_factory=list, max_length=12)
    claims: list[str] = Field(default_factory=list, max_length=12)
    assumptions: list[str] = Field(default_factory=list, max_length=12)
    risks_and_limitations: list[str] = Field(default_factory=list, max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty_note: str = Field(min_length=5, max_length=500)
    alternative_actions: list[AlternativeActionOption] = Field(default_factory=list, max_length=5)
    insufficient_evidence: bool = False

    @field_validator("recommended_next_action", "explanation", "uncertainty_note", mode="before")
    @classmethod
    def _strip_required_text(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value

    @field_validator(
        "cited_chunk_ids",
        "sop_references",
        "supporting_evidence",
        "facts",
        "claims",
        "assumptions",
        "risks_and_limitations",
    )
    @classmethod
    def _dedupe_clean_list(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for item in items:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned[:300])
        return out


class LifecycleEventContext(BaseModel):
    """PII-minimized snapshot of a prior grievance lifecycle event."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    from_status: str | None
    to_status: str
    actor_type: str
    summary: str
    internal_note_redacted: str | None = None
    created_at: datetime


class AuthorizedDuplicateRef(BaseModel):
    """Authorized reference to a linked duplicate grievance (no citizen PII)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    group_id: str
    related_grievance_id: str
    member_role: str
    similarity_score: float


class GrievanceInvestigationContext(BaseModel):
    """Structured, RBAC-scoped, PII-minimized context passed to the recommendation agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    grievance_id: str
    category_id: str
    category_name: str
    department_id: str
    department_name: str
    priority: str
    status: str
    policy_sla_days: int
    sla_due_at: datetime
    reopened_count: int
    policy_sensitive: bool
    policy_identity_hiding: bool
    redaction_mode: str
    redactions_applied: int
    redacted_description: str
    lifecycle_events: list[LifecycleEventContext] = Field(default_factory=list)
    authorized_duplicates: list[AuthorizedDuplicateRef] = Field(default_factory=list)
    evidence_metadata: dict[str, str | int | bool | None] = Field(default_factory=dict)


class HistoricalCaseContext(BaseModel):
    """Minimal non-PII historical reference snippet when authorized."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    grievance_id: str
    category_id: str
    department_id: str
    status: str
    retrieval_source: Literal["HISTORICAL_CATEGORY_MATCH"] = "HISTORICAL_CATEGORY_MATCH"


class RetrievalBundleMetadata(BaseModel):
    """Summary metadata captured alongside retrieved SOP/evidence chunks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    retrieval_mode: RetrievalMode
    insufficient_evidence: bool
    conflicting_evidence: bool
    chunk_count: int
