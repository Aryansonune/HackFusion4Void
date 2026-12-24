"""API routes for Phase 4.9 Grounded Resolution Recommendation Agent & review lifecycle."""

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.ai import LLMGateway
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.recommendation import (
    GenerateRecommendationRequest,
    ResolutionRecommendationListResponse,
    ResolutionRecommendationResponse,
    ReviewRecommendationRequest,
    SubmitRecommendationReviewRequest,
)
from app.services.recommendation_service import (
    generate_resolution_recommendation,
    get_recommendation_detail,
    get_recommendation_llm_gateway,
    list_grievance_recommendations,
    review_recommendation,
    submit_recommendation_for_review,
)

router = APIRouter(prefix="/api/v1", tags=["recommendations"])


@router.post(
    "/grievances/{grievance_id}/recommendations",
    response_model=ResolutionRecommendationResponse,
    status_code=status.HTTP_201_CREATED,
)
def generate_recommendation_endpoint(
    payload: GenerateRecommendationRequest,
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_recommendation_llm_gateway),
) -> ResolutionRecommendationResponse:
    """Generate an advisory, source-grounded resolution recommendation (never changes grievance status)."""
    return generate_resolution_recommendation(
        db,
        user=current_user,
        grievance_id=grievance_id,
        payload=payload,
        llm_gateway=llm_gateway,
    )


@router.get(
    "/grievances/{grievance_id}/recommendations",
    response_model=ResolutionRecommendationListResponse,
)
def list_recommendations_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ResolutionRecommendationListResponse:
    """List resolution recommendations for an authorized grievance."""
    items = list_grievance_recommendations(db, user=current_user, grievance_id=grievance_id)
    return ResolutionRecommendationListResponse(items=items, total=len(items))


@router.get(
    "/recommendations/{recommendation_id}",
    response_model=ResolutionRecommendationResponse,
)
def get_recommendation_endpoint(
    recommendation_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ResolutionRecommendationResponse:
    """Fetch an individual recommendation (RBAC checked against parent grievance)."""
    return get_recommendation_detail(db, user=current_user, recommendation_id=recommendation_id)


@router.post(
    "/recommendations/{recommendation_id}/submit",
    response_model=ResolutionRecommendationResponse,
)
def submit_recommendation_endpoint(
    payload: SubmitRecommendationReviewRequest,
    recommendation_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ResolutionRecommendationResponse:
    """Submit a DRAFT or NEEDS_REVISION recommendation for officer review (PENDING_REVIEW)."""
    return submit_recommendation_for_review(
        db,
        user=current_user,
        recommendation_id=recommendation_id,
        payload=payload,
    )


@router.post(
    "/recommendations/{recommendation_id}/review",
    response_model=ResolutionRecommendationResponse,
)
def review_recommendation_endpoint(
    payload: ReviewRecommendationRequest,
    recommendation_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ResolutionRecommendationResponse:
    """Approve, reject, or request revision on a PENDING_REVIEW recommendation."""
    return review_recommendation(
        db,
        user=current_user,
        recommendation_id=recommendation_id,
        payload=payload,
    )
