"""Citizen grievance submission, policy snapshot, and idempotency service."""

from datetime import timedelta
import hashlib
import hmac
import json

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import sqlite_write_ctx
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditOutcome,
    AuditResourceType,
)
from app.models.grievance import Grievance, GrievanceStatus
from app.models.grievance_status_history import (
    GrievanceStatusHistory,
    HistoryActorType,
)
from app.models.user import User
from app.schemas.grievance import GrievanceCreateRequest
from app.services.audit_service import add_success_audit, record_business_failure_audit
from app.services.category_policy import CategoryNotFoundError, get_category_policy

MAX_IDEMPOTENCY_KEY_LENGTH = 128
MAX_GRIEVANCE_ID_LENGTH = 36


def normalize_idempotency_key(raw_key: str | None) -> str:
    """Validate and trim the required Idempotency-Key header."""
    if raw_key is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Idempotency-Key header is required.",
        )
    cleaned = raw_key.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Idempotency-Key header must not be blank.",
        )
    if len(cleaned) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Idempotency-Key header must not exceed {MAX_IDEMPOTENCY_KEY_LENGTH} characters.",
        )
    return cleaned


def normalize_grievance_id(raw_id: str) -> str:
    """Trim surrounding whitespace and validate grievance_id length bounds."""
    cleaned = raw_id.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="grievance_id must not be blank.",
        )
    if len(cleaned) > MAX_GRIEVANCE_ID_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"grievance_id must not exceed {MAX_GRIEVANCE_ID_LENGTH} characters.",
        )
    return cleaned


def compute_grievance_request_hash(payload: GrievanceCreateRequest) -> str:
    """Compute a deterministic SHA-256 hex digest over normalized submission fields."""
    canonical = {
        "category_id": payload.category_id,
        "title": payload.title,
        "complaint_text": payload.complaint_text,
        "input_language": payload.input_language.value,
        "broad_location_taluka": payload.broad_location_taluka,
        "broad_location_locality": payload.broad_location_locality,
        "confirm_submission": payload.confirm_submission,
    }
    encoded = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _find_by_citizen_idempotency_key(
    db: Session,
    *,
    citizen_user_id: str,
    idempotency_key: str,
) -> Grievance | None:
    return db.scalar(
        select(Grievance).where(
            Grievance.citizen_user_id == citizen_user_id,
            Grievance.idempotency_key == idempotency_key,
        )
    )


def _resolve_idempotency_collision(
    db: Session,
    existing: Grievance,
    *,
    citizen_user_id: str,
    request_hash: str,
) -> tuple[Grievance, bool]:
    if hmac.compare_digest(existing.idempotency_request_hash, request_hash):
        return existing, True
    record_business_failure_audit(
        db,
        action=AuditAction.GRIEVANCE_IDEMPOTENCY_CONFLICT,
        actor_type=AuditActorType.CITIZEN,
        actor_user_id=citizen_user_id,
        resource_type=AuditResourceType.GRIEVANCE,
        resource_id=None,
        outcome=AuditOutcome.DENIED,
        metadata={"outcome_reason": "payload_mismatch_409"},
    )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Idempotency key already used with a different request payload.",
    )


def submit_grievance(
    db: Session,
    *,
    citizen: User,
    idempotency_key: str | None,
    payload: GrievanceCreateRequest,
) -> tuple[Grievance, bool]:
    """Create a citizen grievance with idempotency-first ordering, policy snapshot, and audit.

    Returns ``(grievance, is_replay)``.
    """
    citizen_id = citizen.user_id
    if payload.confirm_submission is not True:
        record_business_failure_audit(
            db,
            action=AuditAction.GRIEVANCE_SUBMITTED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=None,
            outcome=AuditOutcome.FAILURE,
            metadata={
                "input_language": payload.input_language.value,
                "outcome_reason": "confirmation_required",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Explicit citizen confirmation (confirm_submission=true) is required.",
        )

    cleaned_key = normalize_idempotency_key(idempotency_key)
    request_hash = compute_grievance_request_hash(payload)

    # Check citizen-scoped idempotency BEFORE fetching current Category Master policy
    # so retries remain stable even if Category Master changes after submission.
    existing = _find_by_citizen_idempotency_key(
        db,
        citizen_user_id=citizen_id,
        idempotency_key=cleaned_key,
    )
    if existing is not None:
        return _resolve_idempotency_collision(
            db,
            existing,
            citizen_user_id=citizen_id,
            request_hash=request_hash,
        )

    try:
        policy = get_category_policy(db, payload.category_id)
    except CategoryNotFoundError as exc:
        record_business_failure_audit(
            db,
            action=AuditAction.GRIEVANCE_SUBMITTED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=None,
            outcome=AuditOutcome.FAILURE,
            metadata={
                "input_language": payload.input_language.value,
                "outcome_reason": "unknown_category",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown category_id '{payload.category_id}'.",
        ) from exc

    initial_status = (
        GrievanceStatus.UNDER_HUMAN_REVIEW
        if policy.requires_human_review
        else GrievanceStatus.SUBMITTED
    )
    submitted_at = utc_now()
    sla_due_at = submitted_at + timedelta(days=policy.sla_days)

    grievance = Grievance(
        citizen_user_id=citizen_id,
        title=payload.title,
        complaint_text=payload.complaint_text,
        input_language=payload.input_language.value,
        broad_location_taluka=payload.broad_location_taluka,
        broad_location_locality=payload.broad_location_locality,
        citizen_confirmed=payload.confirm_submission,
        category_id=policy.category_id,
        department_id=policy.responsible_department_id,
        policy_category=policy.category,
        policy_subcategory=policy.subcategory,
        policy_department_id=policy.responsible_department_id,
        policy_department_name=policy.responsible_department,
        policy_sla_days=policy.sla_days,
        policy_sensitive=policy.sensitive,
        policy_identity_hiding=policy.identity_hiding,
        policy_default_priority=policy.default_priority,
        policy_auto_resolution_allowed=policy.auto_resolution_allowed,
        policy_requires_human_review=policy.requires_human_review,
        policy_auto_close_allowed=policy.auto_close_allowed,
        policy_routing_mode=policy.routing_mode,
        policy_note=policy.policy_note,
        status=initial_status.value,
        priority=policy.default_priority,
        resolution_actor=None,
        ai_auto_closed=False,
        resolution_summary=None,
        reopened_count=0,
        created_at=submitted_at,
        sla_due_at=sla_due_at,
        updated_at=submitted_at,
        resolved_at=None,
        closed_at=None,
        idempotency_key=cleaned_key,
        idempotency_request_hash=request_hash,
    )

    try:
        with sqlite_write_ctx(db):
            db.add(grievance)
            db.flush()
            initial_summary = (
                "Grievance submitted and routed for human review."
                if initial_status == GrievanceStatus.UNDER_HUMAN_REVIEW
                else "Grievance submitted and confirmed by citizen."
            )
            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=None,
                    to_status=initial_status.value,
                    actor_type=HistoryActorType.CITIZEN.value,
                    actor_user_id=citizen_id,
                    citizen_summary=initial_summary,
                    internal_note=None,
                    outcome_summary=None,
                    outcome_actor=None,
                    outcome_at=None,
                    created_at=submitted_at,
                )
            )
            add_success_audit(
                db,
                action=AuditAction.GRIEVANCE_SUBMITTED,
                actor_type=AuditActorType.CITIZEN,
                actor_user_id=citizen_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=grievance.grievance_id,
                policy_sensitive=policy.sensitive,
                policy_identity_hiding=policy.identity_hiding,
                has_grievance=True,
                created_at=submitted_at,
                metadata={
                    "category_id": policy.category_id,
                    "department_id": policy.responsible_department_id,
                    "initial_status": initial_status.value,
                    "policy_sensitive": policy.sensitive,
                    "policy_identity_hiding": policy.identity_hiding,
                    "policy_requires_human_review": policy.requires_human_review,
                    "policy_routing_mode": policy.routing_mode,
                    "input_language": payload.input_language.value,
                    "outcome_reason": "created",
                },
            )
            db.commit()
    except IntegrityError as exc:
        db.rollback()
        raced = _find_by_citizen_idempotency_key(
            db,
            citizen_user_id=citizen_id,
            idempotency_key=cleaned_key,
        )
        if raced is not None:
            return _resolve_idempotency_collision(
                db,
                raced,
                citizen_user_id=citizen_id,
                request_hash=request_hash,
            )
        record_business_failure_audit(
            db,
            action=AuditAction.GRIEVANCE_SUBMITTED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=None,
            outcome=AuditOutcome.FAILURE,
            policy_sensitive=policy.sensitive,
            policy_identity_hiding=policy.identity_hiding,
            has_grievance=False,
            metadata={
                "category_id": policy.category_id,
                "department_id": policy.responsible_department_id,
                "input_language": payload.input_language.value,
                "outcome_reason": "integrity_error",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Grievance submission violated a database integrity constraint.",
        ) from exc

    db.refresh(grievance)
    return grievance, False


def list_citizen_grievances(
    db: Session,
    *,
    citizen_user_id: str,
    status_filter: GrievanceStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Grievance], int]:
    """List grievances belonging strictly to the authenticated citizen."""
    filters = [Grievance.citizen_user_id == citizen_user_id]
    if status_filter is not None:
        filters.append(Grievance.status == status_filter.value)

    total = int(
        db.scalar(select(func.count(Grievance.grievance_id)).where(*filters)) or 0
    )
    items = list(
        db.scalars(
            select(Grievance)
            .where(*filters)
            .order_by(Grievance.created_at.desc(), Grievance.grievance_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return items, total


def get_citizen_grievance(
    db: Session,
    *,
    citizen_user_id: str,
    grievance_id: str,
) -> Grievance:
    """Fetch a single grievance owned by the authenticated citizen, else raise 404."""
    cleaned_id = normalize_grievance_id(grievance_id)
    grievance = db.scalar(
        select(Grievance).where(
            Grievance.grievance_id == cleaned_id,
            Grievance.citizen_user_id == citizen_user_id,
        )
    )
    if grievance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Grievance not found.",
        )
    return grievance
