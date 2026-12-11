"""Authentication, password rotation, Admin bootstrap, and user-management services."""

from contextlib import nullcontext
import threading

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import require_jwt_secret_key, settings
from app.core.security import (
    create_access_token,
    hash_password,
    run_dummy_password_verify,
    verify_password,
)
from app.db.types import utc_now
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance, GrievanceStatus
from app.models.grievance_assignment import (
    AssignmentEndedReason,
    GrievanceAssignment,
)
from app.models.grievance_status_history import (
    GrievanceStatusHistory,
    HistoryActorType,
)
from app.models.user import User, UserRole
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminUpdateUserRequest,
    CitizenRegisterRequest,
    normalize_email,
    validate_non_blank_text,
)

ADMIN_MIN_PASSWORD_LENGTH = 12

# SQLite ignores SELECT ... FOR UPDATE and locks the whole file only on writes.
# This process-local lock serializes Admin-pool/target updates in SQLite tests
# and single-process local dev; multi-process PostgreSQL uses deterministic
# ascending `ORDER BY user_id ASC ... FOR UPDATE` row locks instead.
_sqlite_admin_update_lock = threading.Lock()


def _end_read_transaction_before_hashing(db: Session) -> None:
    """Close any clean read-only transaction before acquiring an Argon2 slot."""
    if db.in_transaction() and not db.new and not db.dirty and not db.deleted:
        db.rollback()


def _ensure_department_exists(db: Session, department_id: str) -> None:
    department = db.get(DepartmentDirectory, department_id)
    if department is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown department_id '{department_id}'.",
        )


def _validate_role_department_shape(
    *,
    role: UserRole,
    department_id: str | None,
    can_handle_sensitive: bool,
) -> None:
    """Pure-Python structural validation for role, department_id, and clearance."""
    if role == UserRole.OFFICER:
        if not department_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="OFFICER accounts require a valid department_id.",
            )
        return

    if department_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{role.value} accounts must not specify a department_id.",
        )
    if can_handle_sensitive:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{role.value} accounts cannot hold officer sensitive clearance.",
        )


def _validate_role_department_and_clearance(
    db: Session,
    *,
    role: UserRole,
    department_id: str | None,
    can_handle_sensitive: bool,
) -> None:
    _validate_role_department_shape(
        role=role,
        department_id=department_id,
        can_handle_sensitive=can_handle_sensitive,
    )
    if role == UserRole.OFFICER and department_id is not None:
        _ensure_department_exists(db, department_id)


def _validate_admin_password_strength(password: str) -> None:
    if not password.strip() or len(password) < ADMIN_MIN_PASSWORD_LENGTH or len(password) > 128:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"ADMIN passwords must be between {ADMIN_MIN_PASSWORD_LENGTH} and 128 characters.",
        )


def _commit_new_user(db: Session, user: User) -> User:
    """Persist a new user and translate duplicate-email races into HTTP 409."""
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already registered.",
        ) from exc
    db.refresh(user)
    return user


def register_citizen(db: Session, payload: CitizenRegisterRequest) -> User:
    """Create an active CITIZEN account; hashes outside DB transactions."""
    _end_read_transaction_before_hashing(db)
    password_hash = hash_password(payload.password)

    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already registered.",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=password_hash,
        role=UserRole.CITIZEN.value,
        department_id=None,
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    return _commit_new_user(db, user)


def authenticate_user(db: Session, *, email: str, password: str) -> tuple[User, str, int]:
    """Authenticate credentials against live DB state without holding a DB tx open during Argon2."""
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        _end_read_transaction_before_hashing(db)
        run_dummy_password_verify(password)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = user.user_id
    stored_hash = user.password_hash
    stored_is_active = user.is_active
    _end_read_transaction_before_hashing(db)

    if not verify_password(password, stored_hash) or not stored_is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    live_user = db.scalar(
        select(User)
        .where(User.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if live_user is None or not live_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    secret_key = require_jwt_secret_key()
    token, expires_in = create_access_token(
        user_id=live_user.user_id,
        role=live_user.role,
        token_version=live_user.token_version,
        secret_key=secret_key,
        algorithm=settings.jwt_algorithm,
        expires_minutes=settings.access_token_expire_minutes,
    )
    live_user.last_login_at = utc_now()
    db.commit()
    db.refresh(live_user)
    return live_user, token, expires_in


def change_user_password(
    db: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    """Verify current password, rotate Argon2id hash, and atomically increment token_version."""
    if current_password == new_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="New password must differ from current password.",
        )

    user_id = user.user_id
    user_role = user.role
    stored_hash = user.password_hash
    if user_role == UserRole.ADMIN.value and len(new_password) < ADMIN_MIN_PASSWORD_LENGTH:
        _validate_admin_password_strength(new_password)

    # End the read transaction opened by get_current_user before waiting on Argon2.
    _end_read_transaction_before_hashing(db)

    if not verify_password(current_password, stored_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    new_password_hash = hash_password(new_password)

    locked_user = db.scalar(
        select(User)
        .where(User.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked_user is None or not locked_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
        )

    locked_user.password_hash = new_password_hash
    locked_user.token_version = User.token_version + 1
    db.flush()
    db.commit()
    db.refresh(locked_user)


def admin_create_user(db: Session, payload: AdminCreateUserRequest) -> User:
    """Provision an OFFICER, ADMIN, or CITIZEN account by an authenticated ADMIN."""
    _validate_role_department_shape(
        role=payload.role,
        department_id=payload.department_id,
        can_handle_sensitive=payload.can_handle_sensitive,
    )
    if payload.role == UserRole.ADMIN:
        _validate_admin_password_strength(payload.password)

    _end_read_transaction_before_hashing(db)
    password_hash = hash_password(payload.password)

    if payload.role == UserRole.OFFICER and payload.department_id is not None:
        _ensure_department_exists(db, payload.department_id)

    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already registered.",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=password_hash,
        role=payload.role.value,
        department_id=payload.department_id,
        can_handle_sensitive=payload.can_handle_sensitive,
        is_active=True,
        token_version=1,
    )
    return _commit_new_user(db, user)


def admin_list_users(
    db: Session,
    *,
    role: UserRole | None = None,
    department_id: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[User], int]:
    """List user accounts with optional filters and bounded pagination."""
    filters = []
    if role is not None:
        filters.append(User.role == role.value)
    if department_id is not None:
        filters.append(User.department_id == department_id)
    if is_active is not None:
        filters.append(User.is_active == is_active)

    count_stmt = select(func.count(User.user_id)).where(*filters)
    total = int(db.scalar(count_stmt) or 0)

    items_stmt = (
        select(User)
        .where(*filters)
        .order_by(User.created_at.desc(), User.email.asc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(items_stmt).all())
    return items, total


def admin_update_user(
    db: Session,
    *,
    acting_admin: User,
    target_user_id: str,
    payload: AdminUpdateUserRequest,
) -> User:
    """Update user attributes safely with Admin-pool serialization and atomic token_version bump."""
    fields_set = payload.model_fields_set
    if not fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one updatable field must be provided.",
        )

    acting_admin_id = acting_admin.user_id
    dialect_name = db.get_bind().dialect.name
    serialization_ctx = (
        _sqlite_admin_update_lock if dialect_name == "sqlite" else nullcontext()
    )

    with serialization_ctx:
        # Discard any clean read snapshot from get_current_user so SQLite/PG sees fresh committed state.
        if db.in_transaction() and not db.new and not db.dirty and not db.deleted:
            db.rollback()

        # Peek target role to avoid locking all active ADMIN rows when updating OFFICER/CITIZEN accounts.
        # Non-ADMIN accounts cannot be promoted to ADMIN via PATCH, so role cannot escalate concurrently.
        target_role_peek = db.scalar(
            select(User.role).where(User.user_id == target_user_id)
        )
        if db.in_transaction() and not db.new and not db.dirty and not db.deleted:
            db.rollback()

        if target_role_peek == UserRole.ADMIN.value:
            user_lock_predicate = (
                (User.user_id == acting_admin_id)
                | (User.user_id == target_user_id)
                | ((User.role == UserRole.ADMIN.value) & (User.is_active.is_(True)))
            )
        else:
            user_lock_predicate = User.user_id.in_(
                sorted({acting_admin_id, target_user_id})
            )

        locked_users = list(
            db.scalars(
                select(User)
                .where(user_lock_predicate)
                .order_by(User.user_id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )

        acting_still_active = any(
            u.user_id == acting_admin_id and u.role == UserRole.ADMIN.value and u.is_active
            for u in locked_users
        )
        if not acting_still_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        target = next((u for u in locked_users if u.user_id == target_user_id), None)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found.",
            )

        next_role = (
            payload.role
            if "role" in fields_set and payload.role is not None
            else UserRole(target.role)
        )
        next_department_id = (
            payload.department_id if "department_id" in fields_set else target.department_id
        )
        next_clearance = (
            bool(payload.can_handle_sensitive)
            if "can_handle_sensitive" in fields_set and payload.can_handle_sensitive is not None
            else target.can_handle_sensitive
        )
        next_active = (
            bool(payload.is_active)
            if "is_active" in fields_set and payload.is_active is not None
            else target.is_active
        )
        next_full_name = (
            payload.full_name
            if "full_name" in fields_set and payload.full_name is not None
            else target.full_name
        )

        if target.role != UserRole.ADMIN.value and next_role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Promoting existing accounts to ADMIN via PATCH is disabled until forced "
                    "password rotation is implemented. Provision ADMIN accounts via CLI or "
                    "POST /api/v1/admin/users."
                ),
            )

        if target.user_id == acting_admin_id:
            if not next_active:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Administrators cannot deactivate their own account.",
                )
            if next_role != UserRole.ADMIN:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Administrators cannot downgrade their own role.",
                )

        if (
            target.role == UserRole.ADMIN.value
            and target.is_active
            and (next_role != UserRole.ADMIN or not next_active)
        ):
            active_admin_count = int(
                db.scalar(
                    select(func.count(User.user_id)).where(
                        User.role == UserRole.ADMIN.value,
                        User.is_active.is_(True),
                    )
                )
                or 0
            )
            if active_admin_count <= 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot deactivate or demote the last active administrator.",
                )

        _validate_role_department_and_clearance(
            db,
            role=next_role,
            department_id=next_department_id,
            can_handle_sensitive=next_clearance,
        )

        security_state_changed = (
            next_role.value != target.role
            or next_department_id != target.department_id
            or next_clearance != target.can_handle_sensitive
            or next_active != target.is_active
        )

        # Atomic officer lifecycle revocation hook following global lock order:
        # users (already locked above) -> grievances -> grievance_assignments.
        if target.role == UserRole.OFFICER.value:
            full_revocation = (
                (not next_active)
                or (next_role != UserRole.OFFICER)
                or (next_department_id != target.department_id)
            )
            clearance_revoked = bool(target.can_handle_sensitive) and (not next_clearance)
            if full_revocation or clearance_revoked:
                candidate_gids = list(
                    db.scalars(
                        select(GrievanceAssignment.grievance_id)
                        .where(
                            GrievanceAssignment.officer_user_id == target.user_id,
                            GrievanceAssignment.is_active.is_(True),
                        )
                        .distinct()
                    ).all()
                )
                if candidate_gids:
                    locked_grievances = {
                        g.grievance_id: g
                        for g in db.scalars(
                            select(Grievance)
                            .where(Grievance.grievance_id.in_(candidate_gids))
                            .order_by(Grievance.grievance_id.asc())
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        ).all()
                    }
                    locked_assignments = list(
                        db.scalars(
                            select(GrievanceAssignment)
                            .where(
                                GrievanceAssignment.grievance_id.in_(candidate_gids),
                                GrievanceAssignment.officer_user_id == target.user_id,
                                GrievanceAssignment.is_active.is_(True),
                            )
                            .order_by(GrievanceAssignment.assignment_id.asc())
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        ).all()
                    )
                    if not next_active:
                        revocation_reason = AssignmentEndedReason.OFFICER_DEACTIVATED.value
                    elif next_role != UserRole.OFFICER:
                        revocation_reason = AssignmentEndedReason.OFFICER_DEMOTED.value
                    elif next_department_id != target.department_id:
                        revocation_reason = AssignmentEndedReason.OFFICER_DEPT_CHANGED.value
                    else:
                        revocation_reason = AssignmentEndedReason.CLEARANCE_REVOKED.value

                    revoked_at = utc_now()
                    for assignment in locked_assignments:
                        grievance = locked_grievances.get(assignment.grievance_id)
                        if grievance is None:
                            continue
                        is_protected = bool(
                            grievance.policy_sensitive or grievance.policy_identity_hiding
                        )
                        if not (full_revocation or (clearance_revoked and is_protected)):
                            continue

                        assignment.is_active = False
                        assignment.ended_at = revoked_at
                        assignment.ended_by_user_id = acting_admin_id
                        assignment.ended_reason = revocation_reason

                        if grievance.status in (
                            GrievanceStatus.ASSIGNED.value,
                            GrievanceStatus.IN_PROGRESS.value,
                        ):
                            previous_status = grievance.status
                            grievance.status = GrievanceStatus.UNDER_HUMAN_REVIEW.value
                            grievance.updated_at = revoked_at
                            db.add(
                                GrievanceStatusHistory(
                                    grievance_id=grievance.grievance_id,
                                    from_status=previous_status,
                                    to_status=GrievanceStatus.UNDER_HUMAN_REVIEW.value,
                                    actor_type=HistoryActorType.ADMIN.value,
                                    actor_user_id=acting_admin_id,
                                    citizen_summary=(
                                        "Your grievance has been returned for supervisor review "
                                        "and officer reassignment."
                                    ),
                                    internal_note=(
                                        f"Officer assignment terminated automatically due to "
                                        f"{revocation_reason.lower()}."
                                    ),
                                    outcome_summary=None,
                                    outcome_actor=None,
                                    outcome_at=None,
                                    created_at=revoked_at,
                                )
                            )

        target.full_name = next_full_name
        target.role = next_role.value
        target.department_id = next_department_id
        target.can_handle_sensitive = next_clearance
        target.is_active = next_active
        if security_state_changed:
            target.token_version = User.token_version + 1

        db.flush()
        db.commit()
        db.refresh(target)
        return target


def bootstrap_admin_user(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    allow_additional_admin: bool = False,
) -> User:
    """Provision an initial ADMIN via CLI without predictable defaults or silent overwrites."""
    normalized_email = normalize_email(email)
    cleaned_name = validate_non_blank_text(full_name, "full_name")
    if len(cleaned_name) < 2 or len(cleaned_name) > 255:
        raise ValueError("full_name must be between 2 and 255 characters.")
    if not password.strip() or len(password) < ADMIN_MIN_PASSWORD_LENGTH or len(password) > 128:
        raise ValueError(
            f"Admin bootstrap password must be between {ADMIN_MIN_PASSWORD_LENGTH} and 128 characters."
        )

    _end_read_transaction_before_hashing(db)
    password_hash = hash_password(password)

    existing_admin_count = int(
        db.scalar(select(func.count(User.user_id)).where(User.role == UserRole.ADMIN.value)) or 0
    )
    if existing_admin_count > 0 and not allow_additional_admin:
        raise RuntimeError(
            "An ADMIN account already exists. Pass --allow-additional-admin to provision another ADMIN."
        )

    existing_email = db.scalar(select(User).where(User.email == normalized_email))
    if existing_email is not None:
        raise RuntimeError(f"A user with email '{normalized_email}' already exists.")

    admin = User(
        email=normalized_email,
        full_name=cleaned_name,
        password_hash=password_hash,
        role=UserRole.ADMIN.value,
        department_id=None,
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin
