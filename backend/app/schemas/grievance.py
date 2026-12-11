"""Pydantic request and Citizen-safe response schemas for Increment 3 grievances."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.models.grievance import (
    GrievanceLanguage,
    GrievancePriority,
    GrievanceStatus,
)
from app.schemas.auth import validate_non_blank_text


class GrievanceCreateRequest(BaseModel):
    """Citizen-confirmed grievance submission payload."""

    model_config = ConfigDict(extra="forbid")

    category_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=5, max_length=200)
    complaint_text: str = Field(min_length=10, max_length=5000)
    input_language: GrievanceLanguage = GrievanceLanguage.EN
    broad_location_taluka: str = Field(min_length=2, max_length=128)
    broad_location_locality: str = Field(min_length=2, max_length=128)
    confirm_submission: StrictBool

    @field_validator("category_id")
    @classmethod
    def _validate_category_id(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "category_id")
        if len(cleaned) > 32:
            raise ValueError("category_id must not exceed 32 characters.")
        return cleaned

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "title")
        if len(cleaned) < 5:
            raise ValueError("title must be at least 5 characters long.")
        return cleaned

    @field_validator("complaint_text")
    @classmethod
    def _validate_complaint_text(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "complaint_text")
        if len(cleaned) < 10:
            raise ValueError("complaint_text must be at least 10 characters long.")
        return cleaned

    @field_validator("input_language", mode="before")
    @classmethod
    def _normalize_input_language(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("broad_location_taluka")
    @classmethod
    def _validate_taluka(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "broad_location_taluka")
        if len(cleaned) < 2:
            raise ValueError("broad_location_taluka must be at least 2 characters long.")
        return cleaned

    @field_validator("broad_location_locality")
    @classmethod
    def _validate_locality(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "broad_location_locality")
        if len(cleaned) < 2:
            raise ValueError("broad_location_locality must be at least 2 characters long.")
        return cleaned

    @field_validator("confirm_submission")
    @classmethod
    def _require_explicit_confirmation(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "Explicit citizen confirmation (confirm_submission=true) is required."
            )
        return value


class GrievanceCitizenResponse(BaseModel):
    """Citizen-safe grievance projection omitting internal policy and idempotency fields."""

    model_config = ConfigDict(from_attributes=True)

    grievance_id: str
    category_id: str
    department_id: str
    policy_category: str
    policy_subcategory: str
    policy_department_name: str
    policy_sla_days: int
    policy_requires_human_review: bool
    title: str
    complaint_text: str
    input_language: GrievanceLanguage
    broad_location_taluka: str
    broad_location_locality: str
    status: GrievanceStatus
    priority: GrievancePriority
    sla_due_at: datetime
    created_at: datetime
    updated_at: datetime
    reopened_count: int
    resolution_summary: str | None
    resolved_at: datetime | None
    closed_at: datetime | None


class GrievanceListResponse(BaseModel):
    """Paginated list of a citizen's own grievances."""

    items: list[GrievanceCitizenResponse]
    total: int
    limit: int
    offset: int
