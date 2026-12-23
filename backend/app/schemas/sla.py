"""Pydantic v2 response schemas for Phase 4.6 SLA alerts and mock escalation."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.ai.sla_engine import SlaRiskLevel
from app.models.sla_escalation import (
    SlaDispatchOutcome,
    SlaEscalationActionType,
    SlaEscalationStatus,
)


class SlaAlertItemResponse(BaseModel):
    """Minimal, non-PII SLA alert projection for an active grievance."""

    model_config = ConfigDict(frozen=True)

    grievance_id: str
    title: str
    category_id: str
    department_id: str
    status: str
    priority: str
    broad_location_taluka: str
    policy_sensitive: bool
    policy_identity_hiding: bool
    created_at: datetime
    sla_due_at: datetime
    elapsed_hours: float
    remaining_hours: float
    utilization_ratio: float
    risk_level: SlaRiskLevel
    recommended_action: str
    has_active_escalation: bool = False


class SlaAlertListResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[SlaAlertItemResponse]
    total: int
    skipped_invalid_records: int = 0
    risk_counts: dict[str, int] = Field(default_factory=dict)


class SlaEscalationResponse(BaseModel):
    """Structured result for a simulated mock SLA escalation dispatch."""

    model_config = ConfigDict(frozen=True)

    escalation_id: str
    grievance_id: str
    department_id: str
    action_type: SlaEscalationActionType
    status: SlaEscalationStatus
    risk_level: SlaRiskLevel
    mock_webhook_id: str
    is_mock_dispatch: bool = True
    dispatch_outcome: SlaDispatchOutcome
    triggered_by_user_id: str
    grievance_status_unchanged: bool = True
    created_at: datetime
