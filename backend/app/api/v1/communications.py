"""API routes for Phase 4.11 Citizen Communication Intelligence & citizen updates."""

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.ai import LLMGateway
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.communication import (
    CitizenCommunicationListResponse,
    EditCommunicationDraftRequest,
    GenerateCommunicationRequest,
    OfficerCommunicationListResponse,
    OfficerCommunicationResponse,
    ReviewCommunicationRequest,
    SubmitCommunicationReviewRequest,
)
from app.services.communication_delivery import (
    CommunicationDeliveryProvider,
    get_communication_delivery_provider,
)
from app.services.communication_service import (
    edit_communication_draft,
    generate_communication_draft,
    get_communication_llm_gateway,
    get_officer_communication_detail,
    list_citizen_visible_communications,
    list_officer_communications,
    review_communication,
    send_approved_communication,
    submit_communication_for_review,
)

router = APIRouter(prefix="/api/v1", tags=["communications"])


@router.post(
    "/grievances/{grievance_id}/communications",
    response_model=OfficerCommunicationResponse,
    status_code=status.HTTP_201_CREATED,
)
def generate_communication_endpoint(
    payload: GenerateCommunicationRequest,
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_communication_llm_gateway),
) -> OfficerCommunicationResponse:
    """Generate a multilingual citizen communication draft grounded in verified case records."""
    return generate_communication_draft(
        db,
        user=current_user,
        grievance_id=grievance_id,
        payload=payload,
        llm_gateway=llm_gateway,
    )


@router.get(
    "/grievances/{grievance_id}/communications",
    response_model=OfficerCommunicationListResponse,
)
def list_officer_communications_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> OfficerCommunicationListResponse:
    """List all communication drafts and sent updates for an authorized grievance."""
    items = list_officer_communications(db, user=current_user, grievance_id=grievance_id)
    return OfficerCommunicationListResponse(items=items, total=len(items))


@router.get(
    "/communications/{communication_id}",
    response_model=OfficerCommunicationResponse,
)
def get_communication_detail_endpoint(
    communication_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> OfficerCommunicationResponse:
    """Retrieve a single communication record for an authorized officer/admin."""
    return get_officer_communication_detail(
        db, user=current_user, communication_id=communication_id
    )


@router.patch(
    "/communications/{communication_id}",
    response_model=OfficerCommunicationResponse,
)
def edit_communication_endpoint(
    payload: EditCommunicationDraftRequest,
    communication_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> OfficerCommunicationResponse:
    """Edit a DRAFT or NEEDS_REVISION communication before submission."""
    return edit_communication_draft(
        db,
        user=current_user,
        communication_id=communication_id,
        payload=payload,
    )


@router.post(
    "/communications/{communication_id}/submit",
    response_model=OfficerCommunicationResponse,
)
def submit_communication_endpoint(
    payload: SubmitCommunicationReviewRequest,
    communication_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> OfficerCommunicationResponse:
    """Submit a DRAFT or NEEDS_REVISION communication for review."""
    return submit_communication_for_review(
        db,
        user=current_user,
        communication_id=communication_id,
        payload=payload,
    )


@router.post(
    "/communications/{communication_id}/review",
    response_model=OfficerCommunicationResponse,
)
def review_communication_endpoint(
    payload: ReviewCommunicationRequest,
    communication_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> OfficerCommunicationResponse:
    """Approve, reject, or request revision on a PENDING_REVIEW communication."""
    return review_communication(
        db,
        user=current_user,
        communication_id=communication_id,
        payload=payload,
    )


@router.post(
    "/communications/{communication_id}/send",
    response_model=OfficerCommunicationResponse,
)
def send_communication_endpoint(
    communication_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
    delivery_provider: CommunicationDeliveryProvider = Depends(
        get_communication_delivery_provider
    ),
) -> OfficerCommunicationResponse:
    """Dispatch an APPROVED communication through the configured delivery provider."""
    return send_approved_communication(
        db,
        user=current_user,
        communication_id=communication_id,
        delivery_provider=delivery_provider,
    )


@router.get(
    "/citizen/grievances/{grievance_id}/communications",
    response_model=CitizenCommunicationListResponse,
)
def list_citizen_communications_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> CitizenCommunicationListResponse:
    """Citizen-safe endpoint returning ONLY approved/sent updates for the citizen's own grievance."""
    return list_citizen_visible_communications(
        db,
        citizen=current_citizen,
        grievance_id=grievance_id,
    )
