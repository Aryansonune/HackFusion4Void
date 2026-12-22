"""Pydantic v2 structured extraction contracts for Phase 4.2 conversational intake."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.intake_draft import IntakeUrgencyLevel

SupportedIntakeLangCode = Literal[
    "mr",
    "hi",
    "en",
    "kn",
    "te",
    "bho",
    "gu",
    "bn",
    "ta",
    "fr",
    "mixed",
    "uncertain",
]


class IntakeModelExtractionOutput(BaseModel):
    """Strict structured extraction output expected from LLMGateway during Phase 4.2 intake."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detected_language: SupportedIntakeLangCode
    language_confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    language_uncertainty_reason: str | None = Field(default=None, max_length=255)
    candidate_category_id: str | None = Field(default=None, max_length=64)
    category_uncertainty_reason: str | None = Field(default=None, max_length=255)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    broad_location_taluka: str | None = Field(default=None, max_length=128)
    broad_location_locality: str | None = Field(default=None, max_length=128)
    location_district: str | None = Field(default=None, max_length=128)
    location_state: str | None = Field(default=None, max_length=128)
    location_uncertainty_note: str | None = Field(default=None, max_length=255)
    suggested_urgency: IntakeUrgencyLevel = IntakeUrgencyLevel.UNCERTAIN
    urgency_evidence: str | None = Field(default=None, max_length=500)
    extraction_confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    missing_details: list[str] = Field(default_factory=list, max_length=8)
    clarification_questions: list[str] = Field(default_factory=list, max_length=4)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)
    assistant_reply: str = Field(min_length=2, max_length=1200)

    @field_validator(
        "language_uncertainty_reason",
        "candidate_category_id",
        "category_uncertainty_reason",
        "title",
        "description",
        "broad_location_taluka",
        "broad_location_locality",
        "location_district",
        "location_state",
        "location_uncertainty_note",
        "urgency_evidence",
        "assistant_reply",
        mode="before",
    )
    @classmethod
    def _strip_optional_strings(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value

    @field_validator("missing_details", "clarification_questions", "uncertainties")
    @classmethod
    def _clean_string_lists(cls, items: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in items:
            s = item.strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                cleaned.append(s[:250])
        return cleaned
