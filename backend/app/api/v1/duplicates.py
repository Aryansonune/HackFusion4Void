"""API routes for Phase 4.5 deterministic duplicate-grievance detection and grouping."""

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.duplicate import DuplicateGroupStatus
from app.models.user import User, UserRole
from app.schemas.duplicate import (
    CreateDuplicateGroupRequest,
    DuplicateDetectRequest,
    DuplicateDetectResponse,
    DuplicateGroupListResponse,
    DuplicateGroupMemberResponse,
    DuplicateGroupResponse,
    LinkDuplicateMemberRequest,
)
from app.services.duplicate_service import (
    create_duplicate_group,
    detect_duplicates_for_grievance,
    get_duplicate_group_detail,
    link_grievance_to_group,
    list_duplicate_groups,
)

router = APIRouter(prefix="/api/v1", tags=["duplicates"])


@router.post(
    "/grievances/{grievance_id}/duplicates/detect",
    response_model=DuplicateDetectResponse,
)
def detect_duplicates_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    payload: DuplicateDetectRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DuplicateDetectResponse:
    """Run deterministic, explainable duplicate detection for a grievance (advisory only)."""
    req = payload or DuplicateDetectRequest()
    return detect_duplicates_for_grievance(
        db,
        user=current_user,
        grievance_id=grievance_id,
        time_window_days=req.time_window_days,
        similarity_threshold=req.similarity_threshold,
        limit=req.limit,
    )


@router.post(
    "/duplicate-groups",
    response_model=DuplicateGroupResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_duplicate_group_endpoint(
    payload: CreateDuplicateGroupRequest,
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DuplicateGroupResponse:
    """Create a human-approved duplicate group preserving all original grievance records."""
    return create_duplicate_group(db, user=current_user, payload=payload)


@router.get(
    "/duplicate-groups",
    response_model=DuplicateGroupListResponse,
)
def list_duplicate_groups_endpoint(
    department_id: str | None = Query(default=None, max_length=32),
    status_filter: DuplicateGroupStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DuplicateGroupListResponse:
    """List duplicate groups scoped to caller RBAC role and department."""
    return list_duplicate_groups(
        db,
        user=current_user,
        department_id=department_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/duplicate-groups/{group_id}",
    response_model=DuplicateGroupResponse,
)
def get_duplicate_group_endpoint(
    group_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DuplicateGroupResponse:
    """Fetch a duplicate group and its member links."""
    return get_duplicate_group_detail(db, user=current_user, group_id=group_id)


@router.post(
    "/duplicate-groups/{group_id}/members",
    response_model=DuplicateGroupMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def link_duplicate_member_endpoint(
    payload: LinkDuplicateMemberRequest,
    group_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DuplicateGroupMemberResponse:
    """Manually link an additional grievance into an existing OPEN duplicate group."""
    return link_grievance_to_group(
        db,
        user=current_user,
        group_id=group_id,
        grievance_id=payload.grievance_id,
    )
