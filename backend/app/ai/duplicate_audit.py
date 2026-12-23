"""Strict allowlisted PII-safe audit schemas for Phase 4.5 duplicate detection & grouping."""

from typing import Annotated, Literal

from pydantic import Field

from app.models.audit_log import AuditOutcome
from app.schemas.audit import (
    AuditMetadataBase,
    CodeIdStr,
    UUIDStr,
    register_audit_event_schema,
)

DUPLICATE_DETECTION_RUN_ACTION = "DUPLICATE_DETECTION_RUN"
DUPLICATE_GROUP_CREATED_ACTION = "DUPLICATE_GROUP_CREATED"
DUPLICATE_GRIEVANCE_LINKED_ACTION = "DUPLICATE_GRIEVANCE_LINKED"
DUPLICATE_ACCESS_DENIED_ACTION = "DUPLICATE_ACCESS_DENIED"


class DuplicateDetectionRunMetadata(AuditMetadataBase):
    """Non-PII metadata recorded when an officer or admin runs duplicate detection."""

    grievance_id: UUIDStr
    candidate_count: Annotated[int, Field(ge=0, le=100)]
    time_window_days: Annotated[int, Field(ge=1, le=365)]
    threshold: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    max_score: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] | None = None
    department_id: CodeIdStr | None = None
    outcome_reason: Literal["candidates_found", "no_candidates"]


class DuplicateGroupCreatedMetadata(AuditMetadataBase):
    """Non-PII metadata recorded when an authorized human creates a duplicate group."""

    group_id: UUIDStr
    primary_grievance_id: UUIDStr
    department_id: CodeIdStr
    member_count: Annotated[int, Field(ge=2, le=100)]
    outcome_reason: Literal["group_created"]


class DuplicateGrievanceLinkedMetadata(AuditMetadataBase):
    """Non-PII metadata recorded when a grievance is manually linked to a duplicate group."""

    group_id: UUIDStr
    primary_grievance_id: UUIDStr
    duplicate_grievance_id: UUIDStr
    similarity_score: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    department_id: CodeIdStr
    outcome_reason: Literal["linked_by_human"]


class DuplicateAccessDeniedMetadata(AuditMetadataBase):
    """Non-PII metadata recorded when duplicate detection/grouping access is denied."""

    actor_role: str = Field(min_length=2, max_length=32)
    department_id: CodeIdStr | None = None
    outcome_reason: Literal["cross_department_denied", "sensitive_clearance_required"]


def _summary_detection_run(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, DuplicateDetectionRunMetadata)
    return (
        f"Duplicate detection ran for grievance={meta.grievance_id} "
        f"(candidates={meta.candidate_count}, window_days={meta.time_window_days}, "
        f"threshold={meta.threshold})."
    )


def _summary_group_created(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, DuplicateGroupCreatedMetadata)
    return (
        f"Duplicate group created (group={meta.group_id}, "
        f"primary={meta.primary_grievance_id}, members={meta.member_count})."
    )


def _summary_grievance_linked(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, DuplicateGrievanceLinkedMetadata)
    return (
        f"Duplicate grievance linked by human (group={meta.group_id}, "
        f"duplicate={meta.duplicate_grievance_id}, score={meta.similarity_score})."
    )


def _summary_access_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, DuplicateAccessDeniedMetadata)
    return (
        f"Duplicate workflow access denied "
        f"(role={meta.actor_role}, reason={meta.outcome_reason})."
    )


def ensure_duplicate_audit_schemas_registered() -> None:
    """Register strict Phase 4.5 duplicate-detection audit metadata schemas idempotently."""
    register_audit_event_schema(
        DUPLICATE_DETECTION_RUN_ACTION,
        DuplicateDetectionRunMetadata,
        summary_builder=_summary_detection_run,
    )
    register_audit_event_schema(
        DUPLICATE_GROUP_CREATED_ACTION,
        DuplicateGroupCreatedMetadata,
        summary_builder=_summary_group_created,
    )
    register_audit_event_schema(
        DUPLICATE_GRIEVANCE_LINKED_ACTION,
        DuplicateGrievanceLinkedMetadata,
        summary_builder=_summary_grievance_linked,
    )
    register_audit_event_schema(
        DUPLICATE_ACCESS_DENIED_ACTION,
        DuplicateAccessDeniedMetadata,
        summary_builder=_summary_access_denied,
    )


ensure_duplicate_audit_schemas_registered()
