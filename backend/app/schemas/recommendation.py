"""Pydantic v2 API request/response schemas for Phase 4.9 recommendations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.rag_contracts import RetrievalMode, RetrievedChunkEvidence
from app.ai.recommendation_contracts import AlternativeActionOption, EvidenceGapSummary
from app.models.resolution_recommendation import RecommendationStatus


class GenerateRecommendationRequest(BaseModel):
    """Request to generate an evidence-grounded advisory recommendation for a grievance."""

    model_config = ConfigDict(extra="forbid")

    top_k: int = Field(default=5, ge=1, le=10)
    min_relevance_score: float = Field(default=0.05, ge=0.0, le=1.0)
    include_superseded: bool = False
    submit_for_review: bool = True


class SubmitRecommendationReviewRequest(BaseModel):
    """Optional note when submitting a draft or revised recommendation for officer review."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class ReviewRecommendationRequest(BaseModel):
    """Authorized officer review decision (never mutates parent grievance status)."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED", "NEEDS_REVISION"]
    review_comment: str | None = Field(default=None, max_length=1500)

    @field_validator("review_comment")
    @classmethod
    def _clean_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None

    @model_validator(mode="after")
    def _require_comment_for_non_approval(self) -> "ReviewRecommendationRequest":
        if self.decision in {"REJECTED", "NEEDS_REVISION"} and not self.review_comment:
            raise ValueError("review_comment is required when rejecting or requesting revision.")
        return self


class ResolutionRecommendationResponse(BaseModel):
    """API view of a persisted, evidence-grounded advisory resolution recommendation."""

    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    grievance_id: str
    requested_by_user_id: str
    status: RecommendationStatus
    advisory_only: bool
    retrieval_mode: RetrievalMode
    insufficient_evidence: bool
    conflicting_evidence: bool
    invalid_citations_rejected: int
    confidence: float

    recommended_next_action: str
    explanation: str
    uncertainty_note: str
    ai_provider: str | None
    ai_model_name: str | None
    prompt_id: str | None
    prompt_version: str | None

    sop_references: list[str]
    retrieved_evidence: list[RetrievedChunkEvidence]
    cited_chunk_ids: list[str]
    supporting_evidence: list[str]
    evidence_gaps: EvidenceGapSummary
    facts: list[str]
    claims: list[str]
    assumptions: list[str]
    risks_and_limitations: list[str]
    alternative_actions: list[AlternativeActionOption]

    reviewed_by_user_id: str | None
    review_comment: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResolutionRecommendationListResponse(BaseModel):
    items: list[ResolutionRecommendationResponse]
    total: int
