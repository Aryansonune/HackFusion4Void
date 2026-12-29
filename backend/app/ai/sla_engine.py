"""Pure deterministic SLA calculation and breach-risk engine (Phase 4.6 Stage 1).

Uses immutable grievance SLA submission snapshots (`created_at`, `sla_due_at`,
and optional `policy_sla_days`) with timezone-aware UTC calculations.

No database access, no LLM calls, no audit writes, no network requests, and no
mutation of input objects.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class SlaRiskLevel(str, Enum):
    """Deterministic SLA breach-risk bands ordered from least to most severe."""

    NORMAL = "NORMAL"
    AT_RISK = "AT_RISK"
    HIGH_BREACH_RISK = "HIGH_BREACH_RISK"
    BREACHED = "BREACHED"


SLA_RISK_SEVERITY_ORDER: dict[SlaRiskLevel, int] = {
    SlaRiskLevel.BREACHED: 4,
    SlaRiskLevel.HIGH_BREACH_RISK: 3,
    SlaRiskLevel.AT_RISK: 2,
    SlaRiskLevel.NORMAL: 1,
}

SLA_AT_RISK_THRESHOLD = 0.70
SLA_HIGH_BREACH_RISK_THRESHOLD = 0.90
SLA_BREACHED_THRESHOLD = 1.00

_ADVISORY_ACTIONS: dict[SlaRiskLevel, str] = {
    SlaRiskLevel.NORMAL: "Continue standard SLA monitoring and scheduled officer follow-up.",
    SlaRiskLevel.AT_RISK: "Advisory: prioritize active officer review to prevent SLA breach.",
    SlaRiskLevel.HIGH_BREACH_RISK: (
        "Advisory: urgent supervisor attention recommended; human-approved escalation may be considered."
    ),
    SlaRiskLevel.BREACHED: (
        "Advisory: SLA breached; explicit authorized human escalation and status review recommended."
    ),
}


@dataclass(frozen=True)
class SlaAssessment:
    """Immutable deterministic SLA evaluation result."""

    elapsed_hours: float
    remaining_hours: float
    utilization_ratio: float
    risk_level: SlaRiskLevel
    recommended_action: str


def _require_aware_utc(value: datetime | None, field_name: str) -> datetime:
    """Validate that a timestamp is a non-null, timezone-aware datetime and convert to UTC."""
    if value is None or not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a valid timezone-aware datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            f"{field_name} must be timezone-aware (naive timestamps are rejected)."
        )
    return value.astimezone(timezone.utc)


def classify_sla_risk(utilization_ratio: float) -> SlaRiskLevel:
    """Classify utilization strictly from most severe to least severe."""
    if utilization_ratio > SLA_BREACHED_THRESHOLD:
        return SlaRiskLevel.BREACHED
    if utilization_ratio >= SLA_HIGH_BREACH_RISK_THRESHOLD:
        return SlaRiskLevel.HIGH_BREACH_RISK
    if utilization_ratio >= SLA_AT_RISK_THRESHOLD:
        return SlaRiskLevel.AT_RISK
    return SlaRiskLevel.NORMAL


def calculate_sla_status(
    *,
    created_at: datetime | None,
    sla_due_at: datetime | None = None,
    policy_sla_days: int | None = None,
    now_utc: datetime | None = None,
) -> SlaAssessment:
    """Compute deterministic SLA metrics from immutable submission snapshot fields.

    Prefers ``sla_due_at`` directly when supplied; falls back to
    ``created_at + timedelta(days=policy_sla_days)`` only when ``sla_due_at`` is None.
    """
    created = _require_aware_utc(created_at, "created_at")

    if sla_due_at is not None:
        due = _require_aware_utc(sla_due_at, "sla_due_at")
    elif policy_sla_days is not None:
        if isinstance(policy_sla_days, bool) or not isinstance(policy_sla_days, int) or policy_sla_days <= 0:
            raise ValueError("policy_sla_days must be a positive integer.")
        due = created + timedelta(days=policy_sla_days)
    else:
        raise ValueError("Either sla_due_at or policy_sla_days must be provided.")

    if due <= created:
        raise ValueError("sla_due_at must be strictly after created_at.")

    if now_utc is None:
        current = datetime.now(timezone.utc)
    else:
        current = _require_aware_utc(now_utc, "now_utc")

    total_seconds = (due - created).total_seconds()
    if total_seconds <= 0.0:
        raise ValueError("Total SLA duration must be strictly positive.")

    raw_elapsed_seconds = (current - created).total_seconds()
    elapsed_seconds = max(0.0, raw_elapsed_seconds)
    remaining_seconds = total_seconds - elapsed_seconds

    utilization_exact = elapsed_seconds / total_seconds
    risk_level = classify_sla_risk(utilization_exact)

    return SlaAssessment(
        elapsed_hours=round(elapsed_seconds / 3600.0, 4),
        remaining_hours=round(remaining_seconds / 3600.0, 4),
        utilization_ratio=round(utilization_exact, 4),
        risk_level=risk_level,
        recommended_action=_ADVISORY_ACTIONS[risk_level],
    )


def calculate_grievance_sla_status(
    db,
    grievance,
    *,
    now_utc: datetime | None = None,
) -> SlaAssessment:
    """Evaluate SLA using effective reconciled GrievancePolicyState when present, else legacy snapshot."""
    from app.models.policy_version import GrievancePolicyState

    policy_state = db.get(GrievancePolicyState, grievance.grievance_id)
    due_at = policy_state.effective_sla_due_at if policy_state is not None else grievance.sla_due_at
    sla_days = (
        policy_state.effective_sla_days if policy_state is not None else grievance.policy_sla_days
    )
    return calculate_sla_status(
        created_at=grievance.created_at,
        sla_due_at=due_at,
        policy_sla_days=sla_days,
        now_utc=now_utc,
    )
