"""API routes for Phase 4.6 deterministic SLA alerts and mock escalation dispatch."""

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.ai.sla_engine import SlaRiskLevel
from app.api.deps import get_db, require_roles
from app.models.grievance import Grievance
from app.models.user import User, UserRole
from app.schemas.sla import SlaAlertListResponse, SlaEscalationResponse
from app.services.action_webhook_service import (
    _check_grievance_access,
    _raise_access_denied,
    _SlaAccessDeniedError,
    dispatch_mock_sla_escalation,
    list_sla_alerts,
)
from app.services.escalation_timer_service import evaluate_escalation_state


class GrievanceEscalationStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grievance_id: str
    policy_version_code: str | None
    is_legacy_default: bool
    supervisor_hours: int
    senior_hours: int
    current_level: int
    current_level_label: str
    current_deadline_at: str
    is_overdue: bool
    needs_human_intervention: bool
    is_terminal: bool
    deadline_history: list[str]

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


@router.get(
    "/grievances/{grievance_id}/escalation",
    response_model=GrievanceEscalationStatusResponse,
)
def get_grievance_escalation_status_endpoint(
    grievance_id: str = Path(..., min_length=36, max_length=36),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> GrievanceEscalationStatusResponse:
    """Return persisted escalation level, next deadline, history, and human-intervention flag."""
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Grievance '{grievance_id}' not found.",
        )
    try:
        _check_grievance_access(user=current_user, grievance=grievance)
    except _SlaAccessDeniedError as exc:
        _raise_access_denied(db, user=current_user, exc=exc)

    st = evaluate_escalation_state(db, grievance.grievance_id)
    return GrievanceEscalationStatusResponse(
        grievance_id=st.grievance_id,
        policy_version_code=st.policy_version_code,
        is_legacy_default=st.is_legacy_default,
        supervisor_hours=st.windows.supervisor_hours,
        senior_hours=st.windows.senior_hours,
        current_level=st.current_level,
        current_level_label=st.current_level_label,
        current_deadline_at=st.current_deadline_at.isoformat(),
        is_overdue=st.is_overdue,
        needs_human_intervention=st.needs_human_intervention,
        is_terminal=st.is_terminal,
        deadline_history=[dt.isoformat() for dt in st.deadline_history],
    )
