"""Pydantic v2 API schemas for Phase 4.2 multilingual text and voice conversational intake."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.ai.speech.contracts import SpeechLanguageCapability, SpeechLanguageSupportStatus
from app.models.grievance import GrievanceLanguage
from app.models.intake_draft import (
    INTAKE_LANGUAGE_CODES,
    IntakeDraftStatus,
    IntakeModality,
    IntakeTurnRole,
    IntakeUrgencyLevel,
)
from app.schemas.auth import validate_non_blank_text
from app.schemas.grievance import GrievanceCitizenResponse


def _normalize_optional_intake_lang(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if not cleaned:
            return None
        if cleaned not in INTAKE_LANGUAGE_CODES:
            raise ValueError(f"Unsupported intake language code '{cleaned}'.")
        return cleaned
    return value


class IntakeLanguageCapabilityItem(BaseModel):
    """Citizen-facing per-language text and speech capability metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    language_code: str
    language_name: str
    native_label: str
    text_understanding_supported: bool = True
    speech_recognition_status: SpeechLanguageSupportStatus
    notes: str


class IntakeSupportedLanguagesResponse(BaseModel):
    """Authoritative list of all 10 intake languages and speech provider status."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    speech_provider: str
    items: list[IntakeLanguageCapabilityItem]


class IntakeDraftCreateTextRequest(BaseModel):
    """Initiate a conversational intake draft from a citizen's free-form complaint text."""

    model_config = ConfigDict(extra="forbid")

    message_text: str = Field(min_length=2, max_length=6000)
    preferred_language: str | None = Field(default=None, max_length=16)

    @field_validator("message_text")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "message_text")
        if len(cleaned) < 2:
            raise ValueError("message_text must be at least 2 characters long.")
        return cleaned

    @field_validator("preferred_language", mode="before")
    @classmethod
    def _clean_lang(cls, value: object) -> object:
        return _normalize_optional_intake_lang(value)


class IntakeTurnCreateRequest(BaseModel):
    """Append a citizen follow-up message in an ongoing intake conversation."""

    model_config = ConfigDict(extra="forbid")

    message_text: str = Field(min_length=1, max_length=4000)
    preferred_language: str | None = Field(default=None, max_length=16)

    @field_validator("message_text")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        return validate_non_blank_text(value, "message_text")

    @field_validator("preferred_language", mode="before")
    @classmethod
    def _clean_lang(cls, value: object) -> object:
        return _normalize_optional_intake_lang(value)


class IntakeDraftPatchRequest(BaseModel):
    """Explicit citizen edits/corrections to an existing reviewable intake draft."""

    model_config = ConfigDict(extra="forbid")

    candidate_category_id: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=200)
    complaint_text: str | None = Field(default=None, max_length=5000)
    transcript_text: str | None = Field(default=None, max_length=8000)
    citizen_confirmed_language: GrievanceLanguage | None = None
    broad_location_taluka: str | None = Field(default=None, max_length=128)
    broad_location_locality: str | None = Field(default=None, max_length=128)
    location_district: str | None = Field(default=None, max_length=128)
    location_state: str | None = Field(default=None, max_length=128)
    status: Literal[IntakeDraftStatus.ACTIVE, IntakeDraftStatus.READY_FOR_REVIEW, IntakeDraftStatus.ABANDONED] | None = None

    @field_validator(
        "candidate_category_id",
        "title",
        "complaint_text",
        "transcript_text",
        "broad_location_taluka",
        "broad_location_locality",
        "location_district",
        "location_state",
        mode="before",
    )
    @classmethod
    def _clean_optional_str(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value

    @field_validator("citizen_confirmed_language", mode="before")
    @classmethod
    def _clean_confirmed_lang(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class IntakeConfirmSubmitRequest(BaseModel):
    """Explicit citizen confirmation payload converting a draft into a Phase 3 grievance."""

    model_config = ConfigDict(extra="forbid")

    confirm_submission: StrictBool

    @field_validator("confirm_submission")
    @classmethod
    def _require_true(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "Explicit citizen confirmation (confirm_submission=true) is required."
            )
        return value


class IntakeTurnResponse(BaseModel):
    """Citizen-safe conversational turn representation (zero internal prompts/secrets)."""

    model_config = ConfigDict(from_attributes=True)

    turn_id: str
    turn_index: int
    role: IntakeTurnRole
    input_modality: IntakeModality
    message_text: str
    transcript_text: str | None
    detected_language: str | None
    audio_mime_type: str | None
    audio_duration_seconds: float | None
    speech_provider: str | None
    created_at: datetime


class IntakeDraftResponse(BaseModel):
    """Citizen-safe structured grievance draft (omits internal sensitive/identity_hiding flags)."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str
    status: IntakeDraftStatus
    turn_count: int
    candidate_category_id: str | None
    candidate_category_name: str | None
    candidate_subcategory: str | None
    candidate_department_name: str | None
    candidate_requires_human_review: bool | None
    title: str | None
    complaint_text: str | None
    original_text: str
    transcript_text: str | None
    detected_language: str
    language_confidence: float | None
    language_uncertainty_reason: str | None
    citizen_confirmed_language: GrievanceLanguage | None
    broad_location_taluka: str | None
    broad_location_locality: str | None
    location_district: str | None
    location_state: str | None
    location_uncertainty_note: str | None
    suggested_urgency: IntakeUrgencyLevel | None
    urgency_evidence: str | None
    extraction_confidence: float | None
    missing_details: list[str]
    clarification_questions: list[str]
    uncertainties: list[str]
    ready_for_confirmation: bool
    submitted_grievance_id: str | None
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None
    turns: list[IntakeTurnResponse] = Field(default_factory=list)


class IntakeDraftListResponse(BaseModel):
    """Paginated list of citizen-owned intake drafts."""

    items: list[IntakeDraftResponse]
    total: int
    limit: int
    offset: int


class IntakeConfirmSubmitResponse(BaseModel):
    """Confirmed draft linked to the persisted Phase 3 citizen grievance."""

    draft: IntakeDraftResponse
    grievance: GrievanceCitizenResponse
    is_idempotent_replay: bool


class IntakeImageAnalysisItem(BaseModel):
    """Multimodal summary and probabilistic provenance assessment for one uploaded image."""

    filename: str
    content_type: str
    size_bytes: int
    visual_summary: str
    detected_issue_tags: list[str]
    suggested_category_hint: str | None = None
    authenticity_status: str
    provenance_risk: str
    confidence: float
    provenance_signals: list[str]
    advisory_note: str


class IntakeImageAnalysisResponse(BaseModel):
    """Aggregated multimodal analysis and safe provenance assessment across 1-5 images."""

    items: list[IntakeImageAnalysisItem]
    overall_provenance_risk: str
    advisory_note: str


class CitizenEvidenceUploadItem(BaseModel):
    """Persisted citizen evidence image metadata."""

    evidence_id: str
    file_name: str
    content_type: str
    file_size_bytes: int
    authenticity_status: str
    provenance_risk: str


class CitizenEvidenceUploadResponse(BaseModel):
    """Response after attaching citizen evidence images to a submitted grievance."""

    grievance_id: str
    uploaded_count: int
    items: list[CitizenEvidenceUploadItem]


def capability_to_item(cap: SpeechLanguageCapability, *, native_label: str) -> IntakeLanguageCapabilityItem:
    return IntakeLanguageCapabilityItem(
        language_code=cap.language_code,
        language_name=cap.language_name,
        native_label=native_label,
        text_understanding_supported=True,
        speech_recognition_status=cap.gemini_audio_status,
        notes=cap.notes,
    )
