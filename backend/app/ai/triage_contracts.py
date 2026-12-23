"""Strongly typed Pydantic v2 contracts for Phase 4.3 Intelligent Triage & Department Routing."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TriagePriority(str, Enum):
    """Triage urgency/priority levels recommended during Phase 4.3."""

    P1 = "P1"  # Urgent / Critical safety or severe disruption
    P2 = "P2"  # High / Time-sensitive service failure
    P3 = "P3"  # Standard / Routine civic request


class TriageReviewStatus(str, Enum):
    """Human-review lifecycle status for a persisted triage recommendation."""

    PENDING_REVIEW = "PENDING_REVIEW"
    ACCEPTED = "ACCEPTED"
    MODIFIED = "MODIFIED"
    REJECTED = "REJECTED"


class TriageModelOutput(BaseModel):
    """Strict structured triage output expected from LLMGateway (advisory only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category_id: str | None = Field(default=None, max_length=64)
    department_id: str | None = Field(default=None, max_length=64)
    priority: TriagePriority = TriagePriority.P3
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    reasoning_summary: str = Field(min_length=5, max_length=500)
    evidence: list[str] = Field(default_factory=list, max_length=5)
    recommended_next_step: str = Field(min_length=5, max_length=300)
    uncertainty_notes: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("category_id", "department_id", "reasoning_summary", "recommended_next_step", mode="before")
    @classmethod
    def _strip_strings(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value

    @field_validator("evidence", "uncertainty_notes")
    @classmethod
    def _clean_string_lists(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in items:
            s = item.strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                cleaned.append(s[:240])
        return cleaned


class TriagePolicyDecision(BaseModel):
    """Deterministic post-guardrail triage result combining AI proposal with policy rules."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category_id: str
    category_name: str
    department_id: str
    department_name: str
    priority: TriagePriority
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    reasoning_summary: str = Field(min_length=5, max_length=500)
    evidence: tuple[str, ...] = ()
    requires_human_review: bool
    review_reasons: tuple[str, ...] = ()
    recommended_next_step: str = Field(min_length=5, max_length=300)
    policy_guardrail_applied: bool
    fallback_used: bool
    ai_auto_rejected: bool = False
    ai_auto_closed: bool = False
