"""Strict allowlisted PII-safe audit schemas for Phase 4.6 SLA alerts & mock escalation."""

from typing import Literal

from pydantic import Field

from app.models.audit_log import AuditOutcome
from app.schemas.audit import (
    AuditMetadataBase,
    CodeIdStr,
    UUIDStr,
    register_audit_event_schema,
)

SLA_ESCALATION_DISPATCHED_ACTION = "SLA_ESCALATION_DISPATCHED"
SLA_ACCESS_DENIED_ACTION = "SLA_ACCESS_DENIED"


class SlaEscalationDispatchedMetadata(AuditMetadataBase):
    """Non-PII metadata recorded for a simulated mock SLA escalation dispatch."""

    escalation_id: UUIDStr
    grievance_id: UUIDStr
    department_id: CodeIdStr
    risk_level: Literal["NORMAL", "AT_RISK", "HIGH_BREACH_RISK", "BREACHED"]
    mock_webhook_id: str = Field(min_length=2, max_length=64)
    is_mock_dispatch: Literal[True] = True
    dispatch_outcome: Literal["MOCK_DISPATCHED"] = "MOCK_DISPATCHED"
    outcome_reason: Literal["mock_dispatched"] = "mock_dispatched"


class SlaAccessDeniedMetadata(AuditMetadataBase):
    """Non-PII metadata recorded when an SLA escalation action is denied."""

    actor_role: str = Field(min_length=2, max_length=32)
    department_id: CodeIdStr | None = None
    outcome_reason: Literal["cross_department_denied", "sensitive_clearance_required"]


def _summary_escalation_dispatched(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, SlaEscalationDispatchedMetadata)
    return (
        f"Mock SLA escalation dispatched (escalation={meta.escalation_id}, "
        f"grievance={meta.grievance_id}, dept={meta.department_id}, "
        f"risk={meta.risk_level}, mock_webhook={meta.mock_webhook_id})."
    )


def _summary_sla_access_denied(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
    assert isinstance(meta, SlaAccessDeniedMetadata)
    return (
        f"SLA action access denied "
        f"(role={meta.actor_role}, reason={meta.outcome_reason})."
    )


def ensure_sla_audit_schemas_registered() -> None:
    """Register strict Phase 4.6 SLA audit metadata schemas idempotently."""
    register_audit_event_schema(
        SLA_ESCALATION_DISPATCHED_ACTION,
        SlaEscalationDispatchedMetadata,
        summary_builder=_summary_escalation_dispatched,
    )
    register_audit_event_schema(
        SLA_ACCESS_DENIED_ACTION,
        SlaAccessDeniedMetadata,
        summary_builder=_summary_sla_access_denied,
    )


ensure_sla_audit_schemas_registered()
