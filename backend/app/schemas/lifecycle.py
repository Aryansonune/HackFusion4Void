"""Pydantic schemas and role-masked projections for Increment 4 assignments and lifecycle."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.grievance import (
    GrievanceLanguage,
    GrievancePriority,
    GrievanceStatus,
    ResolutionActor,
)
from app.models.grievance_assignment import (
    AssignmentActorType,
    AssignmentEndedReason,
    GrievanceAssignment,
)
from app.models.grievance_status_history import (
    GrievanceStatusHistory,
    HistoryActorType,
)
from app.schemas.auth import validate_non_blank_text


class OfficerTransitionAction(str, Enum):
    """Lifecycle target statuses permitted for an assigned officer."""

    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"


class AdminAdjudicateAction(str, Enum):
    """Supervisor adjudication actions permitted for an ADMIN."""

    REOPEN = "REOPEN"
    CLOSE = "CLOSE"
    REJECT = "REJECT"


def _validate_trimmed_text(value: str, field_label: str, *, min_len: int) -> str:
    cleaned = validate_non_blank_text(value, field_label)
    if len(cleaned) < min_len:
        raise ValueError(f"{field_label} must be at least {min_len} characters long.")
    return cleaned


class AdminAssignGrievanceRequest(BaseModel):
    """Admin request to assign or reassign an eligible officer to a grievance."""

    model_config = ConfigDict(extra="forbid")

    officer_user_id: str = Field(min_length=1, max_length=64)
    department_id: str | None = Field(default=None, max_length=64)
    assignment_reason: str = Field(min_length=5, max_length=1000)
    citizen_summary: str | None = Field(default=None, min_length=5, max_length=1000)

    @field_validator("officer_user_id")
    @classmethod
    def _validate_officer_id(cls, value: str) -> str:
        cleaned = validate_non_blank_text(value, "officer_user_id")
        if len(cleaned) > 36:
            raise ValueError("officer_user_id must not exceed 36 characters.")
        return cleaned

    @field_validator("department_id")
    @classmethod
    def _validate_department_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = validate_non_blank_text(value, "department_id")
        if len(cleaned) > 32:
            raise ValueError("department_id must not exceed 32 characters.")
        return cleaned

    @field_validator("assignment_reason")
    @classmethod
    def _validate_reason(cls, value: str) -> str:
        return _validate_trimmed_text(value, "assignment_reason", min_len=5)

    @field_validator("citizen_summary")
    @classmethod
    def _validate_citizen_summary(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "citizen_summary", min_len=5)


class OfficerTransitionRequest(BaseModel):
    """Assigned officer lifecycle update request."""

    model_config = ConfigDict(extra="forbid")

    target_status: OfficerTransitionAction
    resolution_summary: str | None = Field(default=None, min_length=5, max_length=3000)
    citizen_summary: str | None = Field(default=None, min_length=5, max_length=1000)
    internal_note: str | None = Field(default=None, min_length=3, max_length=2000)

    @field_validator("resolution_summary")
    @classmethod
    def _validate_resolution_summary(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "resolution_summary", min_len=5)

    @field_validator("citizen_summary")
    @classmethod
    def _validate_citizen_summary(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "citizen_summary", min_len=5)

    @field_validator("internal_note")
    @classmethod
    def _validate_internal_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "internal_note", min_len=3)

    @model_validator(mode="after")
    def _validate_resolution_requirements(self) -> "OfficerTransitionRequest":
        if self.target_status == OfficerTransitionAction.RESOLVED:
            if not self.resolution_summary:
                raise ValueError(
                    "resolution_summary is required when transitioning to RESOLVED."
                )
        elif self.resolution_summary is not None:
            raise ValueError(
                "resolution_summary may only be provided when transitioning to RESOLVED."
            )
        return self


class CitizenConfirmResolutionRequest(BaseModel):
    """Owning citizen confirmation request closing a RESOLVED grievance."""

    model_config = ConfigDict(extra="forbid")

    citizen_summary: str | None = Field(default=None, min_length=3, max_length=1000)

    @field_validator("citizen_summary")
    @classmethod
    def _validate_summary(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "citizen_summary", min_len=3)


class CitizenDisputeRequest(BaseModel):
    """Owning citizen dispute request for a RESOLVED or REJECTED grievance."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str) -> str:
        return _validate_trimmed_text(value, "reason", min_len=5)


class AdminAdjudicateRequest(BaseModel):
    """Admin adjudication request for REOPEN, CLOSE, or REJECT actions."""

    model_config = ConfigDict(extra="forbid")

    action: AdminAdjudicateAction
    citizen_summary: str = Field(min_length=5, max_length=1000)
    internal_note: str | None = Field(default=None, min_length=3, max_length=2000)
    rejection_reason: str | None = Field(default=None, min_length=5, max_length=3000)

    @field_validator("citizen_summary")
    @classmethod
    def _validate_citizen_summary(cls, value: str) -> str:
        return _validate_trimmed_text(value, "citizen_summary", min_len=5)

    @field_validator("internal_note")
    @classmethod
    def _validate_internal_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "internal_note", min_len=3)

    @field_validator("rejection_reason")
    @classmethod
    def _validate_rejection_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_trimmed_text(value, "rejection_reason", min_len=5)

    @model_validator(mode="after")
    def _validate_action_fields(self) -> "AdminAdjudicateRequest":
        if self.action == AdminAdjudicateAction.REJECT:
            if not self.rejection_reason:
                raise ValueError("rejection_reason is required for REJECT adjudication.")
        elif self.rejection_reason is not None:
            raise ValueError(
                "rejection_reason may only be provided for REJECT adjudication."
            )
        return self


class GrievanceAssignmentResponse(BaseModel):
    """Immutable-provenance assignment record."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    assignment_id: str
    grievance_id: str
    officer_user_id: str
    department_id: str
    assigned_by_user_id: str | None
    assigned_by_actor_type: AssignmentActorType
    assignment_reason: str
    is_active: bool
    assigned_at: datetime
    ended_at: datetime | None
    ended_by_user_id: str | None
    ended_reason: AssignmentEndedReason | None


class CitizenHistoryEntryResponse(BaseModel):
    """Citizen-safe status history entry omitting internal notes and staff user IDs."""

    history_id: str
    from_status: GrievanceStatus | None
    to_status: GrievanceStatus
    actor_role: HistoryActorType
    citizen_summary: str
    outcome_summary: str | None
    outcome_actor: ResolutionActor | None
    outcome_at: datetime | None
    created_at: datetime


class CitizenHistoryListResponse(BaseModel):
    """Chronological citizen-safe status history for one grievance."""

    grievance_id: str
    items: list[CitizenHistoryEntryResponse]
    total: int


class InternalHistoryEntryResponse(BaseModel):
    """Officer/Admin status history entry masking citizen identity when identity_hiding applies."""

    model_config = ConfigDict(frozen=True)

    history_id: str
    from_status: GrievanceStatus | None
    to_status: GrievanceStatus
    actor_type: HistoryActorType
    actor_user_id: str | None
    citizen_summary: str
    internal_note: str | None
    outcome_summary: str | None
    outcome_actor: ResolutionActor | None
    outcome_at: datetime | None
    created_at: datetime


class OfficerGrievanceListItem(BaseModel):
    """Operational list item omitting complaint_text and resolution_summary."""

    model_config = ConfigDict(from_attributes=True)

    grievance_id: str
    category_id: str
    department_id: str
    policy_category: str
    policy_subcategory: str
    policy_department_name: str
    policy_sla_days: int
    policy_sensitive: bool
    policy_identity_hiding: bool
    policy_requires_human_review: bool
    status: GrievanceStatus
    priority: GrievancePriority
    sla_due_at: datetime
    created_at: datetime
    updated_at: datetime
    reopened_count: int


class OfficerGrievanceListResponse(BaseModel):
    """Paginated queue of grievances assigned to the authenticated officer."""

    items: list[OfficerGrievanceListItem]
    total: int
    limit: int
    offset: int


class AdminGrievanceListItem(OfficerGrievanceListItem):
    """Admin operational list item omitting complaint_text and masking identity_hiding."""

    citizen_user_id: str | None
    policy_auto_close_allowed: bool
    policy_routing_mode: str


class AdminGrievanceListResponse(BaseModel):
    """Paginated operational queue for Admin triage and supervision."""

    items: list[AdminGrievanceListItem]
    total: int
    limit: int
    offset: int


class OfficerGrievanceDetailResponse(BaseModel):
    """Assigned officer grievance detail with identity masking when identity_hiding is enabled."""

    model_config = ConfigDict(frozen=True)

    grievance_id: str
    citizen_user_id: str | None
    category_id: str
    department_id: str
    policy_category: str
    policy_subcategory: str
    policy_department_id: str
    policy_department_name: str
    policy_sla_days: int
    policy_sensitive: bool
    policy_identity_hiding: bool
    policy_default_priority: GrievancePriority
    policy_auto_resolution_allowed: bool
    policy_requires_human_review: bool
    policy_auto_close_allowed: bool
    policy_routing_mode: str
    policy_note: str
    title: str
    complaint_text: str
    input_language: GrievanceLanguage
    broad_location_taluka: str
    broad_location_locality: str
    status: GrievanceStatus
    priority: GrievancePriority
    resolution_actor: ResolutionActor | None
    ai_auto_closed: bool
    resolution_summary: str | None
    reopened_count: int
    created_at: datetime
    sla_due_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None
    active_assignment: GrievanceAssignmentResponse | None
    status_history: list[InternalHistoryEntryResponse]


class AdminGrievanceDetailResponse(OfficerGrievanceDetailResponse):
    """Admin operational grievance detail preserving full assignment provenance and identity masking."""

    model_config = ConfigDict(frozen=True)

    assignments: list[GrievanceAssignmentResponse]


def to_citizen_history_entry(entry: GrievanceStatusHistory) -> CitizenHistoryEntryResponse:
    """Project an append-only history row safely for the owning citizen."""
    return CitizenHistoryEntryResponse(
        history_id=entry.history_id,
        from_status=GrievanceStatus(entry.from_status) if entry.from_status else None,
        to_status=GrievanceStatus(entry.to_status),
        actor_role=HistoryActorType(entry.actor_type),
        citizen_summary=entry.citizen_summary,
        outcome_summary=entry.outcome_summary,
        outcome_actor=ResolutionActor(entry.outcome_actor) if entry.outcome_actor else None,
        outcome_at=entry.outcome_at,
        created_at=entry.created_at,
    )


def to_internal_history_entry(
    entry: GrievanceStatusHistory,
    *,
    identity_hiding: bool,
) -> InternalHistoryEntryResponse:
    """Project an append-only history row for Officer/Admin, masking citizen actor_user_id."""
    masked_actor_id = (
        None
        if identity_hiding and entry.actor_type == HistoryActorType.CITIZEN.value
        else entry.actor_user_id
    )
    return InternalHistoryEntryResponse(
        history_id=entry.history_id,
        from_status=GrievanceStatus(entry.from_status) if entry.from_status else None,
        to_status=GrievanceStatus(entry.to_status),
        actor_type=HistoryActorType(entry.actor_type),
        actor_user_id=masked_actor_id,
        citizen_summary=entry.citizen_summary,
        internal_note=entry.internal_note,
        outcome_summary=entry.outcome_summary,
        outcome_actor=ResolutionActor(entry.outcome_actor) if entry.outcome_actor else None,
        outcome_at=entry.outcome_at,
        created_at=entry.created_at,
    )


def build_admin_list_item(grievance) -> AdminGrievanceListItem:
    """Project a grievance into an Admin list item without complaint_text and with identity masking."""
    return AdminGrievanceListItem(
        grievance_id=grievance.grievance_id,
        citizen_user_id=None if grievance.policy_identity_hiding else grievance.citizen_user_id,
        category_id=grievance.category_id,
        department_id=grievance.department_id,
        policy_category=grievance.policy_category,
        policy_subcategory=grievance.policy_subcategory,
        policy_department_name=grievance.policy_department_name,
        policy_sla_days=grievance.policy_sla_days,
        policy_sensitive=grievance.policy_sensitive,
        policy_identity_hiding=grievance.policy_identity_hiding,
        policy_requires_human_review=grievance.policy_requires_human_review,
        policy_auto_close_allowed=grievance.policy_auto_close_allowed,
        policy_routing_mode=grievance.policy_routing_mode,
        status=GrievanceStatus(grievance.status),
        priority=GrievancePriority(grievance.priority),
        sla_due_at=grievance.sla_due_at,
        created_at=grievance.created_at,
        updated_at=grievance.updated_at,
        reopened_count=grievance.reopened_count,
    )


def build_officer_detail_response(
    *,
    grievance,
    active_assignment: GrievanceAssignment | None,
    history: list[GrievanceStatusHistory],
) -> OfficerGrievanceDetailResponse:
    """Project grievance detail for an assigned eligible officer with identity masking."""
    identity_hiding = bool(grievance.policy_identity_hiding)
    return OfficerGrievanceDetailResponse(
        grievance_id=grievance.grievance_id,
        citizen_user_id=None if identity_hiding else grievance.citizen_user_id,
        category_id=grievance.category_id,
        department_id=grievance.department_id,
        policy_category=grievance.policy_category,
        policy_subcategory=grievance.policy_subcategory,
        policy_department_id=grievance.policy_department_id,
        policy_department_name=grievance.policy_department_name,
        policy_sla_days=grievance.policy_sla_days,
        policy_sensitive=grievance.policy_sensitive,
        policy_identity_hiding=identity_hiding,
        policy_default_priority=GrievancePriority(
    {
        "P1": "CRITICAL",
        "P2": "HIGH",
        "P3": "MEDIUM",
        "P4": "LOW",
    }.get(str(grievance.policy_default_priority).upper(), grievance.policy_default_priority)
),
        policy_auto_resolution_allowed=grievance.policy_auto_resolution_allowed,
        policy_requires_human_review=grievance.policy_requires_human_review,
        policy_auto_close_allowed=grievance.policy_auto_close_allowed,
        policy_routing_mode=grievance.policy_routing_mode,
        policy_note=grievance.policy_note,
        title=grievance.title,
        complaint_text=grievance.complaint_text,
        input_language=GrievanceLanguage(grievance.input_language),
        broad_location_taluka=grievance.broad_location_taluka,
        broad_location_locality=grievance.broad_location_locality,
        status=GrievanceStatus(grievance.status),
        priority=GrievancePriority(grievance.priority),
        resolution_actor=(
            ResolutionActor(grievance.resolution_actor)
            if grievance.resolution_actor
            else None
        ),
        ai_auto_closed=grievance.ai_auto_closed,
        resolution_summary=grievance.resolution_summary,
        reopened_count=grievance.reopened_count,
        created_at=grievance.created_at,
        sla_due_at=grievance.sla_due_at,
        updated_at=grievance.updated_at,
        resolved_at=grievance.resolved_at,
        closed_at=grievance.closed_at,
        active_assignment=(
            GrievanceAssignmentResponse.model_validate(active_assignment)
            if active_assignment is not None
            else None
        ),
        status_history=[
            to_internal_history_entry(item, identity_hiding=identity_hiding)
            for item in history
        ],
    )


def build_admin_detail_response(
    *,
    grievance,
    assignments: list[GrievanceAssignment],
    history: list[GrievanceStatusHistory],
) -> AdminGrievanceDetailResponse:
    """Project grievance detail for Admin with full assignment provenance and identity masking."""
    active_assignment = next((a for a in assignments if a.is_active), None)
    base = build_officer_detail_response(
        grievance=grievance,
        active_assignment=active_assignment,
        history=history,
    )
    return AdminGrievanceDetailResponse(
        **base.model_dump(),
        assignments=[GrievanceAssignmentResponse.model_validate(a) for a in assignments],
    )
