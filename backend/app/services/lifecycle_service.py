"""Grievance assignment isolation, transition engine, and dispute adjudication service."""

from contextlib import nullcontext

from fastapi import HTTPException, status
from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance, GrievanceStatus, ResolutionActor
from app.models.grievance_assignment import (
    AssignmentActorType,
    AssignmentEndedReason,
    GrievanceAssignment,
)
from app.models.grievance_status_history import (
    GrievanceStatusHistory,
    HistoryActorType,
)
from app.models.user import User, UserRole
from app.schemas.lifecycle import (
    AdminAdjudicateAction,
    AdminAdjudicateRequest,
    AdminAssignGrievanceRequest,
    CitizenConfirmResolutionRequest,
    CitizenDisputeRequest,
    OfficerTransitionAction,
    OfficerTransitionRequest,
)
from app.services.auth_service import _sqlite_admin_update_lock
from app.services.grievance_service import normalize_grievance_id

_ASSIGNABLE_STATUSES = {
    GrievanceStatus.SUBMITTED.value,
    GrievanceStatus.UNDER_HUMAN_REVIEW.value,
    GrievanceStatus.REOPENED.value,
    GrievanceStatus.ASSIGNED.value,
    GrievanceStatus.IN_PROGRESS.value,
}

_REJECTABLE_STATUSES = {
    GrievanceStatus.SUBMITTED.value,
    GrievanceStatus.UNDER_HUMAN_REVIEW.value,
    GrievanceStatus.ASSIGNED.value,
    GrievanceStatus.IN_PROGRESS.value,
    GrievanceStatus.DISPUTED.value,
    GrievanceStatus.REOPENED.value,
}


def _discard_clean_read_tx(db: Session) -> None:
    if db.in_transaction() and not db.new and not db.dirty and not db.deleted:
        db.rollback()


def _lock_ctx(db: Session):
    """Serialize SQLite test writes only; PostgreSQL relies on row locks and transactions."""
    return (
        _sqlite_admin_update_lock
        if db.get_bind().dialect.name == "sqlite"
        else nullcontext()
    )


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _lock_users(db: Session, user_ids: list[str]) -> dict[str, User]:
    ordered_ids = sorted(set(user_ids))
    rows = list(
        db.scalars(
            select(User)
            .where(User.user_id.in_(ordered_ids))
            .order_by(User.user_id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    return {row.user_id: row for row in rows}


def _lock_grievance(db: Session, grievance_id: str) -> Grievance | None:
    return db.scalar(
        select(Grievance)
        .where(Grievance.grievance_id == grievance_id)
        .order_by(Grievance.grievance_id.asc())
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _lock_active_assignments(db: Session, grievance_id: str) -> list[GrievanceAssignment]:
    return list(
        db.scalars(
            select(GrievanceAssignment)
            .where(
                GrievanceAssignment.grievance_id == grievance_id,
                GrievanceAssignment.is_active.is_(True),
            )
            .order_by(GrievanceAssignment.assignment_id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )


def _is_officer_eligible_for_grievance(
    *,
    officer: User,
    grievance: Grievance,
    department_id: str,
) -> bool:
    if officer.role != UserRole.OFFICER.value or not officer.is_active:
        return False
    if officer.department_id != department_id:
        return False
    is_protected = bool(grievance.policy_sensitive or grievance.policy_identity_hiding)
    if is_protected and not officer.can_handle_sensitive:
        return False
    return True


def _load_grievance_history(db: Session, grievance_id: str) -> list[GrievanceStatusHistory]:
    return list(
        db.scalars(
            select(GrievanceStatusHistory)
            .where(GrievanceStatusHistory.grievance_id == grievance_id)
            .order_by(
                GrievanceStatusHistory.created_at.asc(),
                GrievanceStatusHistory.history_id.asc(),
            )
        ).all()
    )


def _load_grievance_assignments(
    db: Session,
    grievance_id: str,
) -> list[GrievanceAssignment]:
    return list(
        db.scalars(
            select(GrievanceAssignment)
            .where(GrievanceAssignment.grievance_id == grievance_id)
            .order_by(
                GrievanceAssignment.assigned_at.asc(),
                GrievanceAssignment.assignment_id.asc(),
            )
        ).all()
    )


def get_citizen_grievance_history(
    db: Session,
    *,
    citizen_user_id: str,
    grievance_id: str,
) -> tuple[Grievance, list[GrievanceStatusHistory]]:
    """Return chronological status history for a grievance owned by the citizen."""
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
    return grievance, _load_grievance_history(db, grievance.grievance_id)


def list_officer_assigned_grievances(
    db: Session,
    *,
    officer: User,
    status_filter: GrievanceStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Grievance], int]:
    """List active assigned grievances matching the officer's live department and clearance."""
    if officer.role != UserRole.OFFICER.value or not officer.is_active or not officer.department_id:
        return [], 0

    filters = [
        GrievanceAssignment.grievance_id == Grievance.grievance_id,
        GrievanceAssignment.officer_user_id == officer.user_id,
        GrievanceAssignment.is_active.is_(True),
        GrievanceAssignment.department_id == officer.department_id,
    ]
    if not officer.can_handle_sensitive:
        filters.extend(
            [
                Grievance.policy_sensitive.is_(False),
                Grievance.policy_identity_hiding.is_(False),
            ]
        )
    if status_filter is not None:
        filters.append(Grievance.status == status_filter.value)

    total = int(
        db.scalar(
            select(func.count(Grievance.grievance_id))
            .select_from(Grievance)
            .join(
                GrievanceAssignment,
                GrievanceAssignment.grievance_id == Grievance.grievance_id,
            )
            .where(*filters)
        )
        or 0
    )
    items = list(
        db.scalars(
            select(Grievance)
            .join(
                GrievanceAssignment,
                GrievanceAssignment.grievance_id == Grievance.grievance_id,
            )
            .where(*filters)
            .order_by(Grievance.sla_due_at.asc(), Grievance.grievance_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return items, total


def get_officer_assigned_grievance_detail(
    db: Session,
    *,
    officer: User,
    grievance_id: str,
) -> tuple[Grievance, GrievanceAssignment, list[GrievanceStatusHistory]]:
    """Return detail for an assigned grievance only if live officer eligibility holds."""
    cleaned_id = normalize_grievance_id(grievance_id)
    grievance = db.get(Grievance, cleaned_id)
    active_assignment = db.scalar(
        select(GrievanceAssignment).where(
            GrievanceAssignment.grievance_id == cleaned_id,
            GrievanceAssignment.is_active.is_(True),
        )
    )
    if (
        grievance is None
        or active_assignment is None
        or active_assignment.officer_user_id != officer.user_id
        or not _is_officer_eligible_for_grievance(
            officer=officer,
            grievance=grievance,
            department_id=active_assignment.department_id,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Grievance not found.",
        )
    return grievance, active_assignment, _load_grievance_history(db, grievance.grievance_id)


def list_admin_grievances(
    db: Session,
    *,
    status_filter: GrievanceStatus | None = None,
    department_id: str | None = None,
    category_id: str | None = None,
    policy_sensitive: bool | None = None,
    unassigned_only: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Grievance], int]:
    """List operational grievances for Admin triage and adjudication."""
    filters = []
    if status_filter is not None:
        filters.append(Grievance.status == status_filter.value)
    if department_id is not None:
        cleaned_dept = department_id.strip()
        if not cleaned_dept:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="department_id must not be blank.",
            )
        filters.append(Grievance.department_id == cleaned_dept)
    if category_id is not None:
        cleaned_cat = category_id.strip()
        if not cleaned_cat:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="category_id must not be blank.",
            )
        filters.append(Grievance.category_id == cleaned_cat)
    if policy_sensitive is not None:
        filters.append(Grievance.policy_sensitive.is_(policy_sensitive))
    if unassigned_only is not None:
        active_exists = exists().where(
            GrievanceAssignment.grievance_id == Grievance.grievance_id,
            GrievanceAssignment.is_active.is_(True),
        )
        filters.append(~active_exists if unassigned_only else active_exists)

    total = int(db.scalar(select(func.count(Grievance.grievance_id)).where(*filters)) or 0)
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


def get_admin_grievance_detail(
    db: Session,
    *,
    grievance_id: str,
) -> tuple[Grievance, list[GrievanceAssignment], list[GrievanceStatusHistory]]:
    """Return full grievance operational detail and provenance for Admin."""
    cleaned_id = normalize_grievance_id(grievance_id)
    grievance = db.get(Grievance, cleaned_id)
    if grievance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Grievance not found.",
        )
    return (
        grievance,
        _load_grievance_assignments(db, grievance.grievance_id),
        _load_grievance_history(db, grievance.grievance_id),
    )


def admin_assign_grievance(
    db: Session,
    *,
    acting_admin: User,
    grievance_id: str,
    payload: AdminAssignGrievanceRequest,
) -> tuple[Grievance, list[GrievanceAssignment], list[GrievanceStatusHistory]]:
    """Assign or reassign an eligible officer following global lock order users -> grievances -> assignments."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    acting_admin_id = acting_admin.user_id

    with _lock_ctx(db):
        _discard_clean_read_tx(db)

        # 1. Lock users in deterministic user_id ASC order
        locked_users = _lock_users(db, [acting_admin_id, payload.officer_user_id])
        live_admin = locked_users.get(acting_admin_id)
        if live_admin is None or live_admin.role != UserRole.ADMIN.value or not live_admin.is_active:
            raise _unauthorized()

        target_officer = locked_users.get(payload.officer_user_id)
        if target_officer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target officer user not found.",
            )
        if target_officer.role != UserRole.OFFICER.value or not target_officer.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Target user must be an active OFFICER account.",
            )

        # 2. Lock grievance in grievance_id ASC order
        grievance = _lock_grievance(db, cleaned_gid)
        if grievance is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )
        if grievance.status not in _ASSIGNABLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot assign grievance in status '{grievance.status}'.",
            )

        target_dept_id = payload.department_id or grievance.department_id
        if payload.department_id is not None:
            dept = db.get(DepartmentDirectory, target_dept_id)
            if dept is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Unknown department_id '{target_dept_id}'.",
                )

        if target_officer.department_id != target_dept_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Officer department_id does not match target grievance department.",
            )

        is_protected = bool(grievance.policy_sensitive or grievance.policy_identity_hiding)
        if is_protected and not target_officer.can_handle_sensitive:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Protected grievances require an officer with sensitive-case clearance.",
            )

        # 3. Lock active grievance_assignments in assignment_id ASC order
        active_assignments = _lock_active_assignments(db, grievance.grievance_id)
        now = utc_now()
        was_reassignment = len(active_assignments) > 0
        for prior in active_assignments:
            prior.is_active = False
            prior.ended_at = now
            prior.ended_by_user_id = acting_admin_id
            prior.ended_reason = AssignmentEndedReason.REASSIGNED.value
        if active_assignments:
            db.flush()

        new_assignment = GrievanceAssignment(
            grievance_id=grievance.grievance_id,
            officer_user_id=target_officer.user_id,
            department_id=target_dept_id,
            assigned_by_user_id=acting_admin_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason=payload.assignment_reason,
            is_active=True,
            assigned_at=now,
            ended_at=None,
            ended_by_user_id=None,
            ended_reason=None,
        )
        db.add(new_assignment)

        previous_status = grievance.status
        grievance.department_id = target_dept_id
        grievance.status = GrievanceStatus.ASSIGNED.value
        grievance.updated_at = now

        default_summary = (
            "Grievance reassigned to an authorized department officer."
            if was_reassignment
            else "Grievance assigned to an authorized department officer."
        )
        db.add(
            GrievanceStatusHistory(
                grievance_id=grievance.grievance_id,
                from_status=previous_status,
                to_status=GrievanceStatus.ASSIGNED.value,
                actor_type=HistoryActorType.ADMIN.value,
                actor_user_id=acting_admin_id,
                citizen_summary=payload.citizen_summary or default_summary,
                internal_note=payload.assignment_reason,
                outcome_summary=None,
                outcome_actor=None,
                outcome_at=None,
                created_at=now,
            )
        )

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent assignment conflict detected; retry with current state.",
            ) from exc

        db.refresh(grievance)
        return (
            grievance,
            _load_grievance_assignments(db, grievance.grievance_id),
            _load_grievance_history(db, grievance.grievance_id),
        )


def officer_transition_grievance(
    db: Session,
    *,
    officer: User,
    grievance_id: str,
    payload: OfficerTransitionRequest,
) -> tuple[Grievance, GrievanceAssignment | None, list[GrievanceStatusHistory]]:
    """Execute ASSIGNED -> IN_PROGRESS or ASSIGNED/IN_PROGRESS -> RESOLVED for eligible officer."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    officer_id = officer.user_id

    with _lock_ctx(db):
        _discard_clean_read_tx(db)

        # 1. Lock user
        locked_users = _lock_users(db, [officer_id])
        live_officer = locked_users.get(officer_id)
        if (
            live_officer is None
            or live_officer.role != UserRole.OFFICER.value
            or not live_officer.is_active
        ):
            raise _unauthorized()

        # 2. Lock grievance
        grievance = _lock_grievance(db, cleaned_gid)
        if grievance is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        # 3. Lock active assignments
        active_assignments = _lock_active_assignments(db, grievance.grievance_id)
        active_assignment = active_assignments[0] if active_assignments else None
        if (
            active_assignment is None
            or active_assignment.officer_user_id != live_officer.user_id
            or not _is_officer_eligible_for_grievance(
                officer=live_officer,
                grievance=grievance,
                department_id=active_assignment.department_id,
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        now = utc_now()
        previous_status = grievance.status

        if payload.target_status == OfficerTransitionAction.IN_PROGRESS:
            if previous_status != GrievanceStatus.ASSIGNED.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot transition grievance from '{previous_status}' to IN_PROGRESS.",
                )
            grievance.status = GrievanceStatus.IN_PROGRESS.value
            grievance.updated_at = now
            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=previous_status,
                    to_status=GrievanceStatus.IN_PROGRESS.value,
                    actor_type=HistoryActorType.OFFICER.value,
                    actor_user_id=live_officer.user_id,
                    citizen_summary=payload.citizen_summary
                    or "Department officer has begun working on your grievance.",
                    internal_note=payload.internal_note,
                    outcome_summary=None,
                    outcome_actor=None,
                    outcome_at=None,
                    created_at=now,
                )
            )
            returned_assignment: GrievanceAssignment | None = active_assignment
        else:
            if previous_status not in (
                GrievanceStatus.ASSIGNED.value,
                GrievanceStatus.IN_PROGRESS.value,
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot transition grievance from '{previous_status}' to RESOLVED.",
                )
            assert payload.resolution_summary is not None
            active_assignment.is_active = False
            active_assignment.ended_at = now
            active_assignment.ended_by_user_id = live_officer.user_id
            active_assignment.ended_reason = AssignmentEndedReason.RESOLVED.value

            grievance.status = GrievanceStatus.RESOLVED.value
            grievance.resolution_summary = payload.resolution_summary
            grievance.resolution_actor = ResolutionActor.HUMAN_OFFICER.value
            grievance.ai_auto_closed = False
            grievance.resolved_at = now
            grievance.closed_at = None
            grievance.updated_at = now

            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=previous_status,
                    to_status=GrievanceStatus.RESOLVED.value,
                    actor_type=HistoryActorType.OFFICER.value,
                    actor_user_id=live_officer.user_id,
                    citizen_summary=payload.citizen_summary
                    or "Grievance has been marked resolved; awaiting citizen confirmation.",
                    internal_note=payload.internal_note,
                    outcome_summary=payload.resolution_summary,
                    outcome_actor=ResolutionActor.HUMAN_OFFICER.value,
                    outcome_at=now,
                    created_at=now,
                )
            )
            returned_assignment = None

        db.commit()
        db.refresh(grievance)
        return (
            grievance,
            returned_assignment,
            _load_grievance_history(db, grievance.grievance_id),
        )


def citizen_confirm_resolution(
    db: Session,
    *,
    citizen: User,
    grievance_id: str,
    payload: CitizenConfirmResolutionRequest,
) -> Grievance:
    """Allow owning citizen to confirm a RESOLVED grievance, transitioning it to CLOSED."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    citizen_id = citizen.user_id

    with _lock_ctx(db):
        _discard_clean_read_tx(db)

        locked_users = _lock_users(db, [citizen_id])
        live_citizen = locked_users.get(citizen_id)
        if (
            live_citizen is None
            or live_citizen.role != UserRole.CITIZEN.value
            or not live_citizen.is_active
        ):
            raise _unauthorized()

        grievance = _lock_grievance(db, cleaned_gid)
        if grievance is None or grievance.citizen_user_id != live_citizen.user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        _lock_active_assignments(db, grievance.grievance_id)

        if grievance.status != GrievanceStatus.RESOLVED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot confirm resolution while grievance status is '{grievance.status}'.",
            )

        now = utc_now()
        grievance.status = GrievanceStatus.CLOSED.value
        grievance.closed_at = now
        grievance.updated_at = now

        db.add(
            GrievanceStatusHistory(
                grievance_id=grievance.grievance_id,
                from_status=GrievanceStatus.RESOLVED.value,
                to_status=GrievanceStatus.CLOSED.value,
                actor_type=HistoryActorType.CITIZEN.value,
                actor_user_id=live_citizen.user_id,
                citizen_summary=payload.citizen_summary
                or "Resolution confirmed by citizen.",
                internal_note=None,
                outcome_summary=None,
                outcome_actor=None,
                outcome_at=None,
                created_at=now,
            )
        )
        db.commit()
        db.refresh(grievance)
        return grievance


def citizen_dispute_grievance(
    db: Session,
    *,
    citizen: User,
    grievance_id: str,
    payload: CitizenDisputeRequest,
) -> Grievance:
    """Allow owning citizen to dispute a RESOLVED or REJECTED grievance."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    citizen_id = citizen.user_id

    with _lock_ctx(db):
        _discard_clean_read_tx(db)

        locked_users = _lock_users(db, [citizen_id])
        live_citizen = locked_users.get(citizen_id)
        if (
            live_citizen is None
            or live_citizen.role != UserRole.CITIZEN.value
            or not live_citizen.is_active
        ):
            raise _unauthorized()

        grievance = _lock_grievance(db, cleaned_gid)
        if grievance is None or grievance.citizen_user_id != live_citizen.user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        _lock_active_assignments(db, grievance.grievance_id)

        previous_status = grievance.status
        if previous_status not in (
            GrievanceStatus.RESOLVED.value,
            GrievanceStatus.REJECTED.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot dispute grievance in status '{previous_status}'.",
            )

        now = utc_now()
        grievance.status = GrievanceStatus.DISPUTED.value
        grievance.updated_at = now

        db.add(
            GrievanceStatusHistory(
                grievance_id=grievance.grievance_id,
                from_status=previous_status,
                to_status=GrievanceStatus.DISPUTED.value,
                actor_type=HistoryActorType.CITIZEN.value,
                actor_user_id=live_citizen.user_id,
                citizen_summary=payload.reason,
                internal_note=None,
                outcome_summary=None,
                outcome_actor=None,
                outcome_at=None,
                created_at=now,
            )
        )
        db.commit()
        db.refresh(grievance)
        return grievance


def admin_adjudicate_grievance(
    db: Session,
    *,
    acting_admin: User,
    grievance_id: str,
    payload: AdminAdjudicateRequest,
) -> tuple[Grievance, list[GrievanceAssignment], list[GrievanceStatusHistory]]:
    """Execute Admin REOPEN, CLOSE, or REJECT adjudication preserving original outcome history."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    acting_admin_id = acting_admin.user_id

    with _lock_ctx(db):
        _discard_clean_read_tx(db)

        # 1. Lock user
        locked_users = _lock_users(db, [acting_admin_id])
        live_admin = locked_users.get(acting_admin_id)
        if live_admin is None or live_admin.role != UserRole.ADMIN.value or not live_admin.is_active:
            raise _unauthorized()

        # 2. Lock grievance
        grievance = _lock_grievance(db, cleaned_gid)
        if grievance is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        # 3. Lock active assignments
        active_assignments = _lock_active_assignments(db, grievance.grievance_id)
        now = utc_now()
        previous_status = grievance.status

        if payload.action == AdminAdjudicateAction.REOPEN:
            if previous_status != GrievanceStatus.DISPUTED.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reopen grievance from status '{previous_status}'.",
                )
            for active in active_assignments:
                active.is_active = False
                active.ended_at = now
                active.ended_by_user_id = acting_admin_id
                active.ended_reason = AssignmentEndedReason.DISPUTE_REOPENED.value

            grievance.status = GrievanceStatus.REOPENED.value
            grievance.reopened_count += 1
            grievance.resolution_summary = None
            grievance.resolution_actor = None
            grievance.resolved_at = None
            grievance.closed_at = None
            grievance.ai_auto_closed = False
            grievance.updated_at = now

            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=previous_status,
                    to_status=GrievanceStatus.REOPENED.value,
                    actor_type=HistoryActorType.ADMIN.value,
                    actor_user_id=acting_admin_id,
                    citizen_summary=payload.citizen_summary,
                    internal_note=payload.internal_note,
                    outcome_summary=None,
                    outcome_actor=None,
                    outcome_at=None,
                    created_at=now,
                )
            )
        elif payload.action == AdminAdjudicateAction.CLOSE:
            if previous_status not in (
                GrievanceStatus.RESOLVED.value,
                GrievanceStatus.DISPUTED.value,
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot close grievance from status '{previous_status}'.",
                )
            # Preserve original resolution_summary, resolution_actor, and resolved_at
            # (including resolved_at=None when upholding an originally REJECTED grievance).
            grievance.status = GrievanceStatus.CLOSED.value
            grievance.closed_at = now
            grievance.updated_at = now

            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=previous_status,
                    to_status=GrievanceStatus.CLOSED.value,
                    actor_type=HistoryActorType.ADMIN.value,
                    actor_user_id=acting_admin_id,
                    citizen_summary=payload.citizen_summary,
                    internal_note=payload.internal_note,
                    outcome_summary=None,
                    outcome_actor=None,
                    outcome_at=None,
                    created_at=now,
                )
            )
        else:
            if previous_status not in _REJECTABLE_STATUSES:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reject grievance from status '{previous_status}'.",
                )
            assert payload.rejection_reason is not None
            for active in active_assignments:
                active.is_active = False
                active.ended_at = now
                active.ended_by_user_id = acting_admin_id
                active.ended_reason = AssignmentEndedReason.REJECTED.value

            grievance.status = GrievanceStatus.REJECTED.value
            grievance.resolution_summary = payload.rejection_reason
            grievance.resolution_actor = ResolutionActor.ADMIN_SUPERVISOR.value
            grievance.ai_auto_closed = False
            grievance.resolved_at = None
            grievance.closed_at = None
            grievance.updated_at = now

            db.add(
                GrievanceStatusHistory(
                    grievance_id=grievance.grievance_id,
                    from_status=previous_status,
                    to_status=GrievanceStatus.REJECTED.value,
                    actor_type=HistoryActorType.ADMIN.value,
                    actor_user_id=acting_admin_id,
                    citizen_summary=payload.citizen_summary,
                    internal_note=payload.internal_note,
                    outcome_summary=payload.rejection_reason,
                    outcome_actor=ResolutionActor.ADMIN_SUPERVISOR.value,
                    outcome_at=None,
                    created_at=now,
                )
            )

        db.commit()
        db.refresh(grievance)
        return (
            grievance,
            _load_grievance_assignments(db, grievance.grievance_id),
            _load_grievance_history(db, grievance.grievance_id),
        )
