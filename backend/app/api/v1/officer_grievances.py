"""Officer-only assigned grievance queue, detail, and lifecycle transition endpoints."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.grievance import GrievanceStatus
from app.models.user import User, UserRole
from app.schemas.lifecycle import (
    OfficerGrievanceDetailResponse,
    OfficerGrievanceListItem,
    OfficerGrievanceListResponse,
    OfficerTransitionRequest,
    build_officer_detail_response,
)
from app.services.lifecycle_service import (
    get_officer_assigned_grievance_detail,
    list_officer_assigned_grievances,
    officer_transition_grievance,
)

router = APIRouter(prefix="/api/v1/officer/grievances", tags=["officer-grievances"])


@router.get("", response_model=OfficerGrievanceListResponse)
def list_officer_grievances_endpoint(
    status_filter: GrievanceStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_officer: User = Depends(require_roles(UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> OfficerGrievanceListResponse:
    """List active grievances assigned to the authenticated officer (no complaint_text)."""
    items, total = list_officer_assigned_grievances(
        db,
        officer=current_officer,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return OfficerGrievanceListResponse(
        items=[OfficerGrievanceListItem.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{grievance_id}", response_model=OfficerGrievanceDetailResponse)
def get_officer_grievance_detail_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_officer: User = Depends(require_roles(UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> OfficerGrievanceDetailResponse:
    """Retrieve one assigned grievance detail with identity masking when enabled."""
    grievance, active_assignment, history = get_officer_assigned_grievance_detail(
        db,
        officer=current_officer,
        grievance_id=grievance_id,
    )
    return build_officer_detail_response(
        grievance=grievance,
        active_assignment=active_assignment,
        history=history,
    )


@router.post("/{grievance_id}/transition", response_model=OfficerGrievanceDetailResponse)
def officer_transition_grievance_endpoint(
    payload: OfficerTransitionRequest,
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_officer: User = Depends(require_roles(UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> OfficerGrievanceDetailResponse:
    """Transition an assigned grievance to IN_PROGRESS or RESOLVED."""
    grievance, active_assignment, history = officer_transition_grievance(
        db,
        officer=current_officer,
        grievance_id=grievance_id,
        payload=payload,
    )
    return build_officer_detail_response(
        grievance=grievance,
        active_assignment=active_assignment,
        history=history,
    )
