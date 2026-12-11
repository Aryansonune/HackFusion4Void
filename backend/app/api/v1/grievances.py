"""Citizen-only grievance submission and read endpoints for Phase 3 Increment 3."""

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.grievance import GrievanceStatus
from app.models.user import User, UserRole
from app.schemas.grievance import (
    GrievanceCitizenResponse,
    GrievanceCreateRequest,
    GrievanceListResponse,
)
from app.services.grievance_service import (
    get_citizen_grievance,
    list_citizen_grievances,
    submit_grievance,
)

router = APIRouter(prefix="/api/v1/grievances", tags=["grievances"])


@router.post(
    "",
    response_model=GrievanceCitizenResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {
            "model": GrievanceCitizenResponse,
            "description": "Idempotent replay of an existing grievance submission.",
        },
        409: {
            "description": "Idempotency-Key reused with a different request payload.",
        },
    },
)
def submit_grievance_endpoint(
    response: Response,
    payload: GrievanceCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> GrievanceCitizenResponse:
    """Create a confirmed citizen grievance idempotently with an immutable policy snapshot."""
    grievance, is_replay = submit_grievance(
        db,
        citizen=current_citizen,
        idempotency_key=idempotency_key,
        payload=payload,
    )
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return GrievanceCitizenResponse.model_validate(grievance)


@router.get("", response_model=GrievanceListResponse)
def list_citizen_grievances_endpoint(
    status_filter: GrievanceStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> GrievanceListResponse:
    """List grievances submitted by the authenticated citizen only."""
    items, total = list_citizen_grievances(
        db,
        citizen_user_id=current_citizen.user_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return GrievanceListResponse(
        items=[GrievanceCitizenResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{grievance_id}", response_model=GrievanceCitizenResponse)
def get_citizen_grievance_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> GrievanceCitizenResponse:
    """Retrieve a single grievance belonging strictly to the authenticated citizen."""
    grievance = get_citizen_grievance(
        db,
        citizen_user_id=current_citizen.user_id,
        grievance_id=grievance_id,
    )
    return GrievanceCitizenResponse.model_validate(grievance)
