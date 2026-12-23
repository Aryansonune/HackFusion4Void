"""Pydantic v2 request and response schemas for Phase 4.5 duplicate detection and grouping."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.duplicate_detection import ConfidenceBand
from app.models.duplicate import DuplicateGroupStatus, DuplicateMemberRole


class DuplicateDetectRequest(BaseModel):
    """Optional tuning overrides for deterministic duplicate detection."""

    model_config = ConfigDict(extra="forbid")

    time_window_days: int | None = Field(default=None, ge=1, le=365)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    limit: int | None = Field(default=None, ge=1, le=50)


class DuplicateSignalBreakdownResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    category_score: float
    department_score: float
    location_score: float
    keyword_score: float
    time_proximity_score: float
    days_apart: float


class DuplicateCandidateResponse(BaseModel):
    """Non-PII candidate grievance projection returned by duplicate detection."""

    model_config = ConfigDict(frozen=True)

    grievance_id: str
    title: str
    category_id: str
    department_id: str
    broad_location_taluka: str
    broad_location_locality: str
    status: str
    created_at: datetime
    similarity_score: float = Field(ge=0.0, le=1.0)
    confidence_band: ConfidenceBand
    matching_reasons: list[str]
    signal_breakdown: DuplicateSignalBreakdownResponse
    existing_group_id: str | None = None


class DuplicateDetectResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    grievance_id: str
    time_window_days: int
    similarity_threshold: float
    high_confidence_threshold: float
    advisory_only: bool = True
    auto_action_taken: bool = False
    candidate_count: int
    candidates: list[DuplicateCandidateResponse]


class CreateDuplicateGroupRequest(BaseModel):
    """Authorized human request to group a primary grievance with confirmed duplicate(s)."""

    model_config = ConfigDict(extra="forbid")

    primary_grievance_id: str = Field(min_length=36, max_length=36)
    duplicate_grievance_ids: list[str] = Field(min_length=1, max_length=25)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("duplicate_grievance_ids")
    @classmethod
    def _dedupe_ids(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            cleaned = item.strip()
            if len(cleaned) != 36:
                raise ValueError("Each duplicate grievance_id must be a 36-character UUID string.")
            if cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
        if not out:
            raise ValueError("At least one duplicate grievance_id is required.")
        return out

    @field_validator("notes")
    @classmethod
    def _clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class LinkDuplicateMemberRequest(BaseModel):
    """Authorized human request to link another grievance into an existing OPEN group."""

    model_config = ConfigDict(extra="forbid")

    grievance_id: str = Field(min_length=36, max_length=36)


class DuplicateGroupMemberResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    member_id: str
    group_id: str
    grievance_id: str
    member_role: DuplicateMemberRole
    similarity_score: float | None
    matching_reasons: list[str]
    linked_by_user_id: str
    linked_at: datetime


class DuplicateGroupResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    group_id: str
    primary_grievance_id: str
    department_id: str
    category_id: str
    status: DuplicateGroupStatus
    created_by_user_id: str
    notes: str | None
    created_at: datetime
    updated_at: datetime
    members: list[DuplicateGroupMemberResponse] = Field(default_factory=list)


class DuplicateGroupListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[DuplicateGroupResponse]
    total: int
    limit: int
    offset: int
