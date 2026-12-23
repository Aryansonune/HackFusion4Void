"""Service layer for Phase 4.5 deterministic duplicate detection and human-approved grouping."""

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.duplicate_audit import (
    DUPLICATE_ACCESS_DENIED_ACTION,
    DUPLICATE_DETECTION_RUN_ACTION,
    DUPLICATE_GRIEVANCE_LINKED_ACTION,
    DUPLICATE_GROUP_CREATED_ACTION,
    DuplicateAccessDeniedMetadata,
    DuplicateDetectionRunMetadata,
    DuplicateGrievanceLinkedMetadata,
    DuplicateGroupCreatedMetadata,
    ensure_duplicate_audit_schemas_registered,
)
from app.ai.duplicate_detection import (
    GrievanceSignalSnapshot,
    compute_duplicate_similarity,
)
from app.config import settings
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import AuditActorType, AuditOutcome, AuditResourceType
from app.models.duplicate import (
    DuplicateGroup,
    DuplicateGroupMember,
    DuplicateGroupStatus,
    DuplicateMemberRole,
)
from app.models.grievance import Grievance
from app.models.user import User, UserRole
from app.schemas.duplicate import (
    CreateDuplicateGroupRequest,
    DuplicateCandidateResponse,
    DuplicateDetectResponse,
    DuplicateGroupListResponse,
    DuplicateGroupMemberResponse,
    DuplicateGroupResponse,
    DuplicateSignalBreakdownResponse,
)
from app.services.audit_service import add_success_audit, record_business_failure_audit
from app.services.lifecycle_service import _lock_ctx


def _actor_type(user: User) -> AuditActorType:
    if user.role == UserRole.ADMIN.value:
        return AuditActorType.ADMIN
    return AuditActorType.OFFICER


def _is_protected(grievance: Grievance) -> bool:
    return bool(grievance.policy_sensitive or grievance.policy_identity_hiding)


def _to_snapshot(grievance: Grievance) -> GrievanceSignalSnapshot:
    return GrievanceSignalSnapshot(
        grievance_id=grievance.grievance_id,
        category_id=grievance.category_id,
        department_id=grievance.department_id,
        broad_location_taluka=grievance.broad_location_taluka,
        broad_location_locality=grievance.broad_location_locality,
        title=grievance.title,
        complaint_text=grievance.complaint_text,
        created_at=grievance.created_at,
    )


def _record_access_denied(
    db: Session,
    *,
    user: User,
    department_id: str | None,
    reason: str,
) -> None:
    ensure_duplicate_audit_schemas_registered()
    record_business_failure_audit(
        db,
        action=DUPLICATE_ACCESS_DENIED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.GRIEVANCE,
        resource_id=None,
        outcome=AuditOutcome.DENIED,
        correlation_id=get_correlation_id(),
        metadata=DuplicateAccessDeniedMetadata(
            actor_role=user.role,
            department_id=department_id,
            outcome_reason=reason,  # type: ignore[arg-type]
        ),
    )


class _DuplicateAccessDeniedError(Exception):
    """Internal sentinel allowing lock exit & rollback before persisting denial audits."""

    def __init__(self, *, department_id: str | None, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.department_id = department_id
        self.reason = reason
        self.detail = detail


def _check_grievance_access(
    *,
    user: User,
    grievance: Grievance,
) -> None:
    if user.role == UserRole.ADMIN.value:
        return
    if grievance.department_id != user.department_id:
        raise _DuplicateAccessDeniedError(
            department_id=grievance.department_id,
            reason="cross_department_denied",
            detail="Officers cannot access duplicate workflows for another department's grievance.",
        )
    if _is_protected(grievance) and not user.can_handle_sensitive:
        raise _DuplicateAccessDeniedError(
            department_id=grievance.department_id,
            reason="sensitive_clearance_required",
            detail="Sensitive grievance clearance is required for this grievance.",
        )


def _raise_access_denied(
    db: Session,
    *,
    user: User,
    exc: _DuplicateAccessDeniedError,
) -> None:
    """Persist denial audit strictly outside any SQLite write lock after rollback."""
    db.rollback()
    _record_access_denied(
        db,
        user=user,
        department_id=exc.department_id,
        reason=exc.reason,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=exc.detail,
    ) from exc


def _unauthorized_group_ids_subquery(*, user: User):
    """Subquery of group_ids containing ANY member outside caller's dept or clearance."""
    conditions = [Grievance.department_id != user.department_id]
    if not user.can_handle_sensitive:
        conditions.append(Grievance.policy_sensitive.is_(True))
        conditions.append(Grievance.policy_identity_hiding.is_(True))
    return (
        select(DuplicateGroupMember.group_id)
        .join(Grievance, DuplicateGroupMember.grievance_id == Grievance.grievance_id)
        .where(or_(*conditions))
    )


def _serialize_member(member: DuplicateGroupMember) -> DuplicateGroupMemberResponse:
    return DuplicateGroupMemberResponse(
        member_id=member.member_id,
        group_id=member.group_id,
        grievance_id=member.grievance_id,
        member_role=DuplicateMemberRole(member.member_role),
        similarity_score=member.similarity_score,
        matching_reasons=list(member.matching_reasons_json or []),
        linked_by_user_id=member.linked_by_user_id,
        linked_at=member.linked_at,
    )


def _serialize_group(
    group: DuplicateGroup,
    members: list[DuplicateGroupMember],
) -> DuplicateGroupResponse:
    return DuplicateGroupResponse(
        group_id=group.group_id,
        primary_grievance_id=group.primary_grievance_id,
        department_id=group.department_id,
        category_id=group.category_id,
        status=DuplicateGroupStatus(group.status),
        created_by_user_id=group.created_by_user_id,
        notes=group.notes,
        created_at=group.created_at,
        updated_at=group.updated_at,
        members=[_serialize_member(m) for m in members],
    )


def detect_duplicates_for_grievance(
    db: Session,
    *,
    user: User,
    grievance_id: str,
    time_window_days: int | None = None,
    similarity_threshold: float | None = None,
    limit: int | None = None,
) -> DuplicateDetectResponse:
    """Find deterministic candidate duplicates within a configurable time window (advisory only)."""
    ensure_duplicate_audit_schemas_registered()
    target = db.get(Grievance, grievance_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Grievance '{grievance_id}' not found.",
        )
    try:
        _check_grievance_access(user=user, grievance=target)
    except _DuplicateAccessDeniedError as exc:
        _raise_access_denied(db, user=user, exc=exc)

    window_days = (
        time_window_days
        if time_window_days is not None
        else settings.duplicate_time_window_days
    )
    threshold = (
        similarity_threshold
        if similarity_threshold is not None
        else settings.duplicate_similarity_threshold
    )
    high_threshold = settings.duplicate_high_confidence_threshold
    max_candidates = limit if limit is not None else settings.duplicate_max_candidates

    start_at = target.created_at - timedelta(days=window_days)
    end_at = target.created_at + timedelta(days=window_days)

    stmt = select(Grievance).where(
        Grievance.grievance_id != target.grievance_id,
        Grievance.created_at >= start_at,
        Grievance.created_at <= end_at,
    )
    if user.role == UserRole.OFFICER.value:
        stmt = stmt.where(Grievance.department_id == user.department_id)
        if not user.can_handle_sensitive:
            stmt = stmt.where(
                Grievance.policy_sensitive.is_(False),
                Grievance.policy_identity_hiding.is_(False),
            )

    others = list(db.scalars(stmt).all())
    target_snap = _to_snapshot(target)

    scored_pairs: list[tuple[float, float, Grievance, object]] = []
    for other in others:
        res = compute_duplicate_similarity(
            target_snap,
            _to_snapshot(other),
            time_window_days=window_days,
            similarity_threshold=threshold,
            high_confidence_threshold=high_threshold,
        )
        if res.similarity_score >= threshold:
            scored_pairs.append(
                (res.similarity_score, res.breakdown.time_proximity_score, other, res)
            )

    # Deterministic tie-breaking: highest score, then closest in time, then grievance_id asc
    scored_pairs.sort(key=lambda item: (-item[0], -item[1], item[2].grievance_id))
    selected = scored_pairs[:max_candidates]

    existing_group_map: dict[str, str] = {}
    if selected:
        selected_ids = [item[2].grievance_id for item in selected]
        mem_stmt = (
            select(DuplicateGroupMember)
            .join(DuplicateGroup, DuplicateGroupMember.group_id == DuplicateGroup.group_id)
            .where(DuplicateGroupMember.grievance_id.in_(selected_ids))
        )
        if user.role == UserRole.OFFICER.value:
            mem_stmt = mem_stmt.where(
                DuplicateGroup.department_id == user.department_id,
                ~DuplicateGroup.group_id.in_(_unauthorized_group_ids_subquery(user=user)),
            )
        memberships = list(db.scalars(mem_stmt).all())
        for mem in memberships:
            existing_group_map.setdefault(mem.grievance_id, mem.group_id)

    candidates: list[DuplicateCandidateResponse] = []
    for _score, _tprox, other, res in selected:
        candidates.append(
            DuplicateCandidateResponse(
                grievance_id=other.grievance_id,
                title=other.title,
                category_id=other.category_id,
                department_id=other.department_id,
                broad_location_taluka=other.broad_location_taluka,
                broad_location_locality=other.broad_location_locality,
                status=other.status,
                created_at=other.created_at,
                similarity_score=res.similarity_score,
                confidence_band=res.confidence_band,
                matching_reasons=list(res.matching_reasons),
                signal_breakdown=DuplicateSignalBreakdownResponse(
                    category_score=res.breakdown.category_score,
                    department_score=res.breakdown.department_score,
                    location_score=res.breakdown.location_score,
                    keyword_score=res.breakdown.keyword_score,
                    time_proximity_score=res.breakdown.time_proximity_score,
                    days_apart=res.breakdown.days_apart,
                ),
                existing_group_id=existing_group_map.get(other.grievance_id),
            )
        )

    max_score = candidates[0].similarity_score if candidates else None
    correlation_id = get_correlation_id()
    with _lock_ctx(db):
        add_success_audit(
            db,
            action=DUPLICATE_DETECTION_RUN_ACTION,
            actor_type=_actor_type(user),
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=target.grievance_id,
            correlation_id=correlation_id,
            policy_sensitive=target.policy_sensitive,
            policy_identity_hiding=target.policy_identity_hiding,
            metadata=DuplicateDetectionRunMetadata(
                grievance_id=target.grievance_id,
                candidate_count=len(candidates),
                time_window_days=window_days,
                threshold=round(threshold, 4),
                max_score=max_score,
                department_id=target.department_id,
                outcome_reason="candidates_found" if candidates else "no_candidates",
            ),
        )
        db.commit()

    return DuplicateDetectResponse(
        grievance_id=target.grievance_id,
        time_window_days=window_days,
        similarity_threshold=round(threshold, 4),
        high_confidence_threshold=round(high_threshold, 4),
        advisory_only=True,
        auto_action_taken=False,
        candidate_count=len(candidates),
        candidates=candidates,
    )


def create_duplicate_group(
    db: Session,
    *,
    user: User,
    payload: CreateDuplicateGroupRequest,
) -> DuplicateGroupResponse:
    """Create a human-approved duplicate group without altering any grievance status or text."""
    ensure_duplicate_audit_schemas_registered()

    if payload.primary_grievance_id in payload.duplicate_grievance_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A grievance cannot be marked as a duplicate of itself.",
        )

    correlation_id = get_correlation_id()
    denied_exc: _DuplicateAccessDeniedError | None = None
    with _lock_ctx(db):
        try:
            primary = db.get(Grievance, payload.primary_grievance_id)
            if primary is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Primary grievance '{payload.primary_grievance_id}' not found.",
                )
            _check_grievance_access(user=user, grievance=primary)

            duplicates: list[Grievance] = []
            for dup_id in payload.duplicate_grievance_ids:
                dup = db.get(Grievance, dup_id)
                if dup is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Duplicate grievance '{dup_id}' not found.",
                    )
                _check_grievance_access(user=user, grievance=dup)
                duplicates.append(dup)
        except _DuplicateAccessDeniedError as exc:
            denied_exc = exc
        else:
            now = utc_now()
            group = DuplicateGroup(
                primary_grievance_id=primary.grievance_id,
                department_id=primary.department_id,
                category_id=primary.category_id,
                status=DuplicateGroupStatus.OPEN.value,
                created_by_user_id=user.user_id,
                notes=payload.notes,
                created_at=now,
                updated_at=now,
            )
            db.add(group)
            db.flush()

            primary_member = DuplicateGroupMember(
                group_id=group.group_id,
                grievance_id=primary.grievance_id,
                member_role=DuplicateMemberRole.PRIMARY.value,
                similarity_score=None,
                matching_reasons_json=["primary_reference"],
                linked_by_user_id=user.user_id,
                linked_at=now,
            )
            db.add(primary_member)
            members: list[DuplicateGroupMember] = [primary_member]

            all_grievances = [primary, *duplicates]
            group_sensitive = any(g.policy_sensitive for g in all_grievances)
            group_identity_hiding = any(g.policy_identity_hiding for g in all_grievances)

            primary_snap = _to_snapshot(primary)
            for dup in duplicates:
                res = compute_duplicate_similarity(
                    primary_snap,
                    _to_snapshot(dup),
                    time_window_days=settings.duplicate_time_window_days,
                    similarity_threshold=settings.duplicate_similarity_threshold,
                    high_confidence_threshold=settings.duplicate_high_confidence_threshold,
                )
                mem = DuplicateGroupMember(
                    group_id=group.group_id,
                    grievance_id=dup.grievance_id,
                    member_role=DuplicateMemberRole.DUPLICATE.value,
                    similarity_score=res.similarity_score,
                    matching_reasons_json=list(res.matching_reasons),
                    linked_by_user_id=user.user_id,
                    linked_at=now,
                )
                db.add(mem)
                members.append(mem)

                add_success_audit(
                    db,
                    action=DUPLICATE_GRIEVANCE_LINKED_ACTION,
                    actor_type=_actor_type(user),
                    actor_user_id=user.user_id,
                    resource_type=AuditResourceType.GRIEVANCE,
                    resource_id=dup.grievance_id,
                    correlation_id=correlation_id,
                    policy_sensitive=(primary.policy_sensitive or dup.policy_sensitive),
                    policy_identity_hiding=(
                        primary.policy_identity_hiding or dup.policy_identity_hiding
                    ),
                    metadata=DuplicateGrievanceLinkedMetadata(
                        group_id=group.group_id,
                        primary_grievance_id=primary.grievance_id,
                        duplicate_grievance_id=dup.grievance_id,
                        similarity_score=res.similarity_score,
                        department_id=group.department_id,
                        outcome_reason="linked_by_human",
                    ),
                )

            add_success_audit(
                db,
                action=DUPLICATE_GROUP_CREATED_ACTION,
                actor_type=_actor_type(user),
                actor_user_id=user.user_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=primary.grievance_id,
                correlation_id=correlation_id,
                policy_sensitive=group_sensitive,
                policy_identity_hiding=group_identity_hiding,
                metadata=DuplicateGroupCreatedMetadata(
                    group_id=group.group_id,
                    primary_grievance_id=primary.grievance_id,
                    department_id=group.department_id,
                    member_count=len(members),
                    outcome_reason="group_created",
                ),
            )
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Duplicate group membership conflict occurred; please retry.",
                ) from exc

            db.refresh(group)
            for mem in members:
                db.refresh(mem)
            return _serialize_group(group, members)

    assert denied_exc is not None
    _raise_access_denied(db, user=user, exc=denied_exc)
    raise AssertionError("unreachable")  # pragma: no cover


def link_grievance_to_group(
    db: Session,
    *,
    user: User,
    group_id: str,
    grievance_id: str,
) -> DuplicateGroupMemberResponse:
    """Manually link another grievance into an existing OPEN duplicate group."""
    ensure_duplicate_audit_schemas_registered()
    correlation_id = get_correlation_id()

    denied_exc: _DuplicateAccessDeniedError | None = None
    with _lock_ctx(db):
        try:
            group = db.get(DuplicateGroup, group_id)
            if group is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Duplicate group '{group_id}' not found.",
                )
            if group.status != DuplicateGroupStatus.OPEN.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot add members to a closed duplicate group.",
                )
            if user.role == UserRole.OFFICER.value and group.department_id != user.department_id:
                raise _DuplicateAccessDeniedError(
                    department_id=group.department_id,
                    reason="cross_department_denied",
                    detail="Officers cannot modify another department's duplicate group.",
                )

            primary = db.get(Grievance, group.primary_grievance_id)
            candidate = db.get(Grievance, grievance_id)
            if primary is None or candidate is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Grievance '{grievance_id}' not found.",
                )
            _check_grievance_access(user=user, grievance=primary)
            _check_grievance_access(user=user, grievance=candidate)

            # Enforce access against all existing members so mixed-sensitivity groups fail closed.
            existing_member_grievances = list(
                db.scalars(
                    select(Grievance)
                    .join(
                        DuplicateGroupMember,
                        DuplicateGroupMember.grievance_id == Grievance.grievance_id,
                    )
                    .where(DuplicateGroupMember.group_id == group_id)
                ).all()
            )
            for member_grievance in existing_member_grievances:
                _check_grievance_access(user=user, grievance=member_grievance)
        except _DuplicateAccessDeniedError as exc:
            denied_exc = exc
        else:
            existing = db.scalar(
                select(DuplicateGroupMember).where(
                    DuplicateGroupMember.group_id == group_id,
                    DuplicateGroupMember.grievance_id == grievance_id,
                )
            )
            if existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Grievance '{grievance_id}' is already linked to group '{group_id}'.",
                )

            res = compute_duplicate_similarity(
                _to_snapshot(primary),
                _to_snapshot(candidate),
                time_window_days=settings.duplicate_time_window_days,
                similarity_threshold=settings.duplicate_similarity_threshold,
                high_confidence_threshold=settings.duplicate_high_confidence_threshold,
            )
            now = utc_now()
            member = DuplicateGroupMember(
                group_id=group.group_id,
                grievance_id=candidate.grievance_id,
                member_role=DuplicateMemberRole.DUPLICATE.value,
                similarity_score=res.similarity_score,
                matching_reasons_json=list(res.matching_reasons),
                linked_by_user_id=user.user_id,
                linked_at=now,
            )
            group.updated_at = now
            db.add(member)

            add_success_audit(
                db,
                action=DUPLICATE_GRIEVANCE_LINKED_ACTION,
                actor_type=_actor_type(user),
                actor_user_id=user.user_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=candidate.grievance_id,
                correlation_id=correlation_id,
                policy_sensitive=(primary.policy_sensitive or candidate.policy_sensitive),
                policy_identity_hiding=(
                    primary.policy_identity_hiding or candidate.policy_identity_hiding
                ),
                metadata=DuplicateGrievanceLinkedMetadata(
                    group_id=group.group_id,
                    primary_grievance_id=primary.grievance_id,
                    duplicate_grievance_id=candidate.grievance_id,
                    similarity_score=res.similarity_score,
                    department_id=group.department_id,
                    outcome_reason="linked_by_human",
                ),
            )
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Grievance '{grievance_id}' is already linked to group '{group_id}'.",
                ) from exc

            db.refresh(member)
            return _serialize_member(member)

    assert denied_exc is not None
    _raise_access_denied(db, user=user, exc=denied_exc)
    raise AssertionError("unreachable")  # pragma: no cover


def list_duplicate_groups(
    db: Session,
    *,
    user: User,
    department_id: str | None = None,
    status_filter: DuplicateGroupStatus | None = None,
    limit: int = 20,
    offset: int = 0,
) -> DuplicateGroupListResponse:
    if (
        user.role == UserRole.OFFICER.value
        and department_id is not None
        and department_id != user.department_id
    ):
        _record_access_denied(
            db,
            user=user,
            department_id=department_id,
            reason="cross_department_denied",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Officers cannot list duplicate groups for another department.",
        )

    stmt = select(DuplicateGroup)
    count_stmt = select(func.count(DuplicateGroup.group_id))

    if user.role == UserRole.OFFICER.value:
        unauth_groups = _unauthorized_group_ids_subquery(user=user)
        stmt = stmt.where(
            DuplicateGroup.department_id == user.department_id,
            ~DuplicateGroup.group_id.in_(unauth_groups),
        )
        count_stmt = count_stmt.where(
            DuplicateGroup.department_id == user.department_id,
            ~DuplicateGroup.group_id.in_(unauth_groups),
        )
    elif department_id is not None:
        stmt = stmt.where(DuplicateGroup.department_id == department_id)
        count_stmt = count_stmt.where(DuplicateGroup.department_id == department_id)

    if status_filter is not None:
        stmt = stmt.where(DuplicateGroup.status == status_filter.value)
        count_stmt = count_stmt.where(DuplicateGroup.status == status_filter.value)

    total = int(db.scalar(count_stmt) or 0)
    groups = list(
        db.scalars(
            stmt.order_by(DuplicateGroup.created_at.desc(), DuplicateGroup.group_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    items: list[DuplicateGroupResponse] = []
    if groups:
        gids = [g.group_id for g in groups]
        all_members = list(
            db.scalars(
                select(DuplicateGroupMember)
                .where(DuplicateGroupMember.group_id.in_(gids))
                .order_by(DuplicateGroupMember.linked_at.asc(), DuplicateGroupMember.member_id.asc())
            ).all()
        )
        by_group: dict[str, list[DuplicateGroupMember]] = {}
        for m in all_members:
            by_group.setdefault(m.group_id, []).append(m)
        items = [_serialize_group(g, by_group.get(g.group_id, [])) for g in groups]

    return DuplicateGroupListResponse(items=items, total=total, limit=limit, offset=offset)


def get_duplicate_group_detail(
    db: Session,
    *,
    user: User,
    group_id: str,
) -> DuplicateGroupResponse:
    group = db.get(DuplicateGroup, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Duplicate group '{group_id}' not found.",
        )
    if user.role == UserRole.OFFICER.value and group.department_id != user.department_id:
        _record_access_denied(
            db,
            user=user,
            department_id=group.department_id,
            reason="cross_department_denied",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Officers cannot view another department's duplicate group.",
        )
    members = list(
        db.scalars(
            select(DuplicateGroupMember)
            .where(DuplicateGroupMember.group_id == group_id)
            .order_by(DuplicateGroupMember.linked_at.asc(), DuplicateGroupMember.member_id.asc())
        ).all()
    )
    if user.role == UserRole.OFFICER.value:
        member_ids = [group.primary_grievance_id, *(m.grievance_id for m in members)]
        member_grievances = list(
            db.scalars(select(Grievance).where(Grievance.grievance_id.in_(set(member_ids)))).all()
        )
        try:
            for g in member_grievances:
                _check_grievance_access(user=user, grievance=g)
        except _DuplicateAccessDeniedError as exc:
            _raise_access_denied(db, user=user, exc=exc)
    return _serialize_group(group, members)
