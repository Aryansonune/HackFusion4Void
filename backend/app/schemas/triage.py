"""Pydantic v2 API schemas for Phase 4.3 intelligent triage and human review."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.triage_contracts import TriagePriority, TriageReviewStatus
from app.schemas.auth import validate_non_blank_text


class TriageReviewAction(str, Enum):
    """Authorized human-reviewer decisions for a triage recommendation."""

    ACCEPT = "ACCEPT"
    MODIFY = "MODIFY"
    REJECT = "REJECT"


class TriageReviewRequest(BaseModel):
    """Admin human-review decision accepting, modifying, or rejecting a triage recommendation."""

    model_config = ConfigDict(extra="forbid")

    action: TriageReviewAction
    department_id: str | None = Field(default=None, max_length=32)
    priority: TriagePriority | None = None
    reviewer_notes: str | None = Field(default=None, min_length=3, max_length=1000)

    @field_validator("department_id")
    @classmethod
    def _clean_department_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_non_blank_text(value, "department_id")

    @field_validator("reviewer_notes")
    @classmethod
    def _clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = validate_non_blank_text(value, "reviewer_notes")
        if len(cleaned) < 3:
            raise ValueError("reviewer_notes must be at least 3 characters long.")
        return cleaned


class TriageRecommendationResponse(BaseModel):
    """API projection of a persisted Phase 4.3 triage & routing recommendation."""

    model_config = ConfigDict(from_attributes=True)

    triage_id: str
    grievance_id: str
    requested_by_user_id: str
    ai_category_id: str | None
    ai_department_id: str | None
    ai_priority: TriagePriority
    ai_confidence: float
    ai_model_name: str | None
    ai_provider: str | None
    effective_category_id: str
    effective_department_id: str
    effective_priority: TriagePriority
    reasoning_summary: str
    evidence: list[str]
    requires_human_review: bool
    review_reasons: list[str]
    recommended_next_step: str
    policy_guardrail_applied: bool
    fallback_used: bool
    review_status: TriageReviewStatus
    reviewed_by_user_id: str | None
    reviewed_at: datetime | None
    reviewer_notes: str | None
    created_at: datetime
    updated_at: datetime


class TriageRecommendationListResponse(BaseModel):
    """List of triage recommendations for a grievance ordered newest-first."""

    items: list[TriageRecommendationResponse]
    total: int
