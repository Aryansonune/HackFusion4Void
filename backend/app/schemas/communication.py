"""Pydantic v2 API schemas for Phase 4.11 Citizen Communication Intelligence."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.communication import (
    CommunicationDeliveryStatus,
    CommunicationLanguage,
    CommunicationStatus,
    CommunicationType,
)


class GenerateCommunicationRequest(BaseModel):
    """Officer/Admin request to generate a citizen-safe update draft."""

    model_config = ConfigDict(extra="forbid")

    communication_type: CommunicationType = CommunicationType.STATUS_UPDATE
    language: CommunicationLanguage = CommunicationLanguage.EN
    submit_for_review: bool = False


class EditCommunicationDraftRequest(BaseModel):
    """Officer/Admin edit of a DRAFT or NEEDS_REVISION communication."""

    model_config = ConfigDict(extra="forbid")

    draft_content: str = Field(min_length=15, max_length=2500)
    language: CommunicationLanguage | None = None

    @field_validator("draft_content", mode="before")
    @classmethod
    def _clean_draft(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            return trimmed if trimmed else None
        return value


class SubmitCommunicationReviewRequest(BaseModel):
    """Optional note when submitting a draft for officer review."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class ReviewCommunicationRequest(BaseModel):
    """Authorized officer review decision for a PENDING_REVIEW communication."""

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
    def _require_comment_for_non_approval(self) -> "ReviewCommunicationRequest":
        if self.decision in {"REJECTED", "NEEDS_REVISION"} and not self.review_comment:
            raise ValueError("review_comment is required when rejecting or requesting revision.")
        return self


class OfficerCommunicationResponse(BaseModel):
    """Full officer/admin view of a citizen communication record."""

    model_config = ConfigDict(extra="forbid")

    communication_id: str
    grievance_id: str
    communication_type: CommunicationType
    language: CommunicationLanguage
    draft_content: str
    final_content: str | None
    verified_facts: list[str]
    source_context: dict[str, object]

    ai_provider: str | None
    ai_model_name: str | None
    prompt_id: str | None
    prompt_version: str | None
    fallback_used: bool

    status: CommunicationStatus
    delivery_status: CommunicationDeliveryStatus
    delivery_provider: str | None
    delivery_reference_id: str | None
    delivery_error_sanitized: str | None

    created_by_user_id: str
    reviewed_by_user_id: str | None
    review_comment: str | None
    approved_at: datetime | None
    queued_at: datetime | None
    delivered_at: datetime | None
    created_at: datetime
    updated_at: datetime


class OfficerCommunicationListResponse(BaseModel):
    items: list[OfficerCommunicationResponse]
    total: int


class CitizenCommunicationPublicResponse(BaseModel):
    """Strictly filtered citizen-facing view: APPROVED/QUEUED/SENT only, zero internal metadata."""

    model_config = ConfigDict(extra="forbid")

    communication_id: str
    grievance_id: str
    communication_type: CommunicationType
    language: CommunicationLanguage
    message_content: str
    status: CommunicationStatus
    delivery_status: CommunicationDeliveryStatus
    approved_at: datetime
    delivered_at: datetime | None
    created_at: datetime


class CitizenCommunicationListResponse(BaseModel):
    grievance_id: str
    grievance_status: str
    items: list[CitizenCommunicationPublicResponse]
    total: int
