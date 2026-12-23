"""API routes for Phase 4.6 deterministic SLA alerts and mock escalation dispatch."""

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.ai.sla_engine import SlaRiskLevel
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.sla import SlaAlertListResponse, SlaEscalationResponse
from app.services.action_webhook_service import (
    dispatch_mock_sla_escalation,
    list_sla_alerts,
)

router = APIRouter(prefix="/api/v1", tags=["sla-actions"])


@router.get(
    "/sla/alerts",
    response_model=SlaAlertListResponse,
)
def list_sla_alerts_endpoint(
    department_id: str | None = Query(default=None, max_length=32),
    min_risk: SlaRiskLevel | None = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> SlaAlertListResponse:
    """List active RBAC-scoped SLA alerts sorted most-severe-first (read-only)."""
    return list_sla_alerts(
        db,
        user=current_user,
        department_id=department_id,
        min_risk=min_risk,
    )


@router.post(
    "/grievances/{grievance_id}/escalate",
    response_model=SlaEscalationResponse,
    status_code=status.HTTP_201_CREATED,
)
def escalate_grievance_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> SlaEscalationResponse:
    """Dispatch a simulated mock SLA escalation without modifying grievance lifecycle state."""
    return dispatch_mock_sla_escalation(
        db,
        user=current_user,
        grievance_id=grievance_id,
    )
