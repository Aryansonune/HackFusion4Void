"""Pydantic request and Citizen-safe response schemas for Increment 3 grievances."""

from datetime import datetime
from typing import Any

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
    answers_json: dict[str, Any] = Field(default_factory=dict)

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
    policy_state: "CitizenPolicyFollowUpStateResponse | None" = None
    sla: "CitizenSlaSummaryResponse | None" = None


class CitizenSlaSummaryResponse(BaseModel):
    """Citizen-safe SLA projection derived from effective policy snapshot or legacy fallback."""

    model_config = ConfigDict(extra="forbid")

    sla_due_at: datetime
    sla_days: int
    elapsed_hours: float
    remaining_hours: float
    utilization_ratio: float
    risk_level: str
    is_overdue: bool
    based_on_policy_snapshot: bool
    policy_version_code: str | None = None


class GrievanceListResponse(BaseModel):
    """Paginated list of a citizen's own grievances."""

    items: list[GrievanceCitizenResponse]
    total: int
    limit: int
    offset: int


class PolicyFieldPromptItem(BaseModel):
    """Citizen-safe field definition for missing required follow-up questions."""

    model_config = ConfigDict(extra="forbid")

    field_id: str
    prompt: str
    type: str
    constraint: str = ""


class CitizenPolicyFollowUpStateResponse(BaseModel):
    """Citizen-safe effective policy state and remaining required follow-up fields."""

    model_config = ConfigDict(extra="forbid")

    effective_policy_version_code: str
    effective_department_id: str
    effective_sla_days: int
    effective_sla_due_at: datetime
    missing_required_fields: list[PolicyFieldPromptItem] = Field(default_factory=list)
    answers_json: dict[str, Any] = Field(default_factory=dict)


class CitizenFollowUpRequest(BaseModel):
    """Partial or complete follow-up answers for a grievance's stored policy version."""

    model_config = ConfigDict(extra="forbid")

    answers_json: dict[str, Any] = Field(min_length=1)


class CitizenFollowUpResponse(BaseModel):
    """Result of submitting follow-up answers for an open grievance."""

    model_config = ConfigDict(extra="forbid")

    grievance_id: str
    effective_policy_version_code: str
    missing_required_fields: list[PolicyFieldPromptItem] = Field(default_factory=list)
    answers_json: dict[str, Any] = Field(default_factory=dict)
    completed: bool
    idempotent_replay: bool = False
