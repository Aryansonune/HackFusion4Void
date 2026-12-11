"""Admin-only grievance operational queue, assignment, and dispute adjudication endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.grievance import GrievanceStatus
from app.models.user import User, UserRole
from app.schemas.lifecycle import (
    AdminAdjudicateRequest,
    AdminAssignGrievanceRequest,
    AdminGrievanceDetailResponse,
    AdminGrievanceListResponse,
    build_admin_detail_response,
    build_admin_list_item,
)
from app.services.lifecycle_service import (
    admin_adjudicate_grievance,
    admin_assign_grievance,
    get_admin_grievance_detail,
    list_admin_grievances,
)

router = APIRouter(prefix="/api/v1/admin/grievances", tags=["admin-grievances"])


@router.get("", response_model=AdminGrievanceListResponse)
def list_admin_grievances_endpoint(
    status_filter: GrievanceStatus | None = Query(default=None, alias="status"),
    department_id: str | None = Query(default=None, max_length=64),
    category_id: str | None = Query(default=None, max_length=64),
    policy_sensitive: bool | None = Query(default=None),
    unassigned_only: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AdminGrievanceListResponse:
    """List operational grievances without complaint_text and with identity masking."""
    items, total = list_admin_grievances(
        db,
        status_filter=status_filter,
        department_id=department_id,
        category_id=category_id,
        policy_sensitive=policy_sensitive,
        unassigned_only=unassigned_only,
        limit=limit,
        offset=offset,
    )
    return AdminGrievanceListResponse(
        items=[build_admin_list_item(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{grievance_id}", response_model=AdminGrievanceDetailResponse)
def get_admin_grievance_detail_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AdminGrievanceDetailResponse:
    """Retrieve operational detail, assignment provenance, and masked history when identity-hiding."""
    grievance, assignments, history = get_admin_grievance_detail(
        db,
        grievance_id=grievance_id,
    )
    return build_admin_detail_response(
        grievance=grievance,
        assignments=assignments,
        history=history,
    )


@router.post("/{grievance_id}/assign", response_model=AdminGrievanceDetailResponse)
def admin_assign_grievance_endpoint(
    payload: AdminAssignGrievanceRequest,
    grievance_id: str = Path(..., min_length=1, max_length=64),
    acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AdminGrievanceDetailResponse:
    """Assign or reassign an eligible department officer to a grievance."""
    grievance, assignments, history = admin_assign_grievance(
        db,
        acting_admin=acting_admin,
        grievance_id=grievance_id,
        payload=payload,
    )
    return build_admin_detail_response(
        grievance=grievance,
        assignments=assignments,
        history=history,
    )


@router.post("/{grievance_id}/adjudicate", response_model=AdminGrievanceDetailResponse)
def admin_adjudicate_grievance_endpoint(
    payload: AdminAdjudicateRequest,
    grievance_id: str = Path(..., min_length=1, max_length=64),
    acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AdminGrievanceDetailResponse:
    """Execute Admin REOPEN, CLOSE, or REJECT adjudication."""
    grievance, assignments, history = admin_adjudicate_grievance(
        db,
        acting_admin=acting_admin,
        grievance_id=grievance_id,
        payload=payload,
    )
    return build_admin_detail_response(
        grievance=grievance,
        assignments=assignments,
        history=history,
    )
