"""Phase 4.6 Stage 1 unit tests for deterministic SLA calculation engine."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.ai.sla_engine import (
    SlaAssessment,
    SlaRiskLevel,
    calculate_sla_status,
)


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_sla_all_four_risk_levels_and_exact_boundaries() -> None:
    created = _utc(2026, 12, 1, 0, 0)
    # 100 hours total makes boundary ratios exact in floating point.
    due = created + timedelta(hours=100)

    cases = [
        (0.0, SlaRiskLevel.NORMAL, 0.0, 100.0),
        (50.0, SlaRiskLevel.NORMAL, 50.0, 50.0),
        (69.99, SlaRiskLevel.NORMAL, 69.99, 30.01),
        (70.0, SlaRiskLevel.AT_RISK, 70.0, 30.0),
        (89.99, SlaRiskLevel.AT_RISK, 89.99, 10.01),
        (90.0, SlaRiskLevel.HIGH_BREACH_RISK, 90.0, 10.0),
        (100.0, SlaRiskLevel.HIGH_BREACH_RISK, 100.0, 0.0),
        (101.0, SlaRiskLevel.BREACHED, 101.0, -1.0),
    ]
    for elapsed_h, expected_risk, expected_elapsed, expected_remaining in cases:
        result = calculate_sla_status(
            created_at=created,
            sla_due_at=due,
            now_utc=created + timedelta(hours=elapsed_h),
        )
        assert isinstance(result, SlaAssessment)
        assert result.risk_level is expected_risk
        assert result.elapsed_hours == pytest.approx(expected_elapsed)
        assert result.remaining_hours == pytest.approx(expected_remaining)
        assert result.utilization_ratio == pytest.approx(elapsed_h / 100.0)
        assert result.recommended_action.strip() != ""


def test_sla_before_creation_clamps_elapsed_to_zero() -> None:
    created = _utc(2026, 12, 10, 12, 0)
    due = created + timedelta(hours=48)
    early_now = created - timedelta(hours=6)

    result = calculate_sla_status(created_at=created, sla_due_at=due, now_utc=early_now)
    assert result.elapsed_hours == 0.0
    assert result.remaining_hours == 48.0
    assert result.utilization_ratio == 0.0
    assert result.risk_level is SlaRiskLevel.NORMAL


def test_sla_prefers_immutable_due_snapshot_and_supports_policy_days_fallback() -> None:
    created = _utc(2026, 12, 1, 0, 0)
    snapshot_due = created + timedelta(days=2)  # 48h

    # Even if policy_sla_days disagrees, immutable sla_due_at snapshot wins.
    res_snapshot = calculate_sla_status(
        created_at=created,
        sla_due_at=snapshot_due,
        policy_sla_days=10,
        now_utc=created + timedelta(hours=48),
    )
    assert res_snapshot.utilization_ratio == 1.0
    assert res_snapshot.risk_level is SlaRiskLevel.HIGH_BREACH_RISK

    # Fallback when sla_due_at is omitted uses policy_sla_days.
    res_fallback = calculate_sla_status(
        created_at=created,
        sla_due_at=None,
        policy_sla_days=5,  # 120h
        now_utc=created + timedelta(hours=60),
    )
    assert res_fallback.elapsed_hours == 60.0
    assert res_fallback.remaining_hours == 60.0
    assert res_fallback.utilization_ratio == 0.5
    assert res_fallback.risk_level is SlaRiskLevel.NORMAL


def test_sla_missing_and_invalid_inputs_raise_explicitly() -> None:
    created = _utc(2026, 12, 1, 0, 0)
    due = created + timedelta(days=3)

    # Missing created_at
    with pytest.raises(ValueError, match="created_at"):
        calculate_sla_status(created_at=None, sla_due_at=due, now_utc=created)

    # Missing both sla_due_at and policy_sla_days
    with pytest.raises(ValueError, match="sla_due_at or policy_sla_days"):
        calculate_sla_status(created_at=created, sla_due_at=None, policy_sla_days=None, now_utc=created)

    # Invalid policy_sla_days (zero, negative, bool)
    for bad_days in (0, -3, False, True):
        with pytest.raises(ValueError, match="policy_sla_days"):
            calculate_sla_status(
                created_at=created,
                sla_due_at=None,
                policy_sla_days=bad_days,  # type: ignore[arg-type]
                now_utc=created,
            )

    # Inconsistent timestamps (due == created and due < created)
    with pytest.raises(ValueError, match="strictly after"):
        calculate_sla_status(created_at=created, sla_due_at=created, now_utc=created)
    with pytest.raises(ValueError, match="strictly after"):
        calculate_sla_status(
            created_at=created,
            sla_due_at=created - timedelta(hours=1),
            now_utc=created,
        )


def test_sla_timezone_aware_conversion_and_naive_rejection() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    created_ist = datetime(2026, 12, 1, 5, 30, tzinfo=ist)  # 00:00 UTC
    due_ist = datetime(2026, 12, 5, 5, 30, tzinfo=ist)  # 96h later
    now_utc = _utc(2026, 12, 3, 0, 0)  # 48h elapsed

    result = calculate_sla_status(created_at=created_ist, sla_due_at=due_ist, now_utc=now_utc)
    assert result.elapsed_hours == 48.0
    assert result.remaining_hours == 48.0
    assert result.utilization_ratio == 0.5
    assert result.risk_level is SlaRiskLevel.NORMAL

    naive = datetime(2026, 12, 1, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        calculate_sla_status(created_at=naive, sla_due_at=due_ist, now_utc=now_utc)
    with pytest.raises(ValueError, match="timezone-aware"):
        calculate_sla_status(created_at=created_ist, sla_due_at=naive, now_utc=now_utc)
    with pytest.raises(ValueError, match="timezone-aware"):
        calculate_sla_status(created_at=created_ist, sla_due_at=due_ist, now_utc=naive)


def test_sla_deterministic_output_and_no_input_mutation() -> None:
    grievance = SimpleNamespace(
        created_at=_utc(2026, 12, 1, 8, 0),
        sla_due_at=_utc(2026, 12, 3, 8, 0),
        policy_sla_days=2,
        status="IN_PROGRESS",
    )
    snapshot = dict(grievance.__dict__)
    now_utc = _utc(2026, 12, 2, 20, 0)

    r1 = calculate_sla_status(
        created_at=grievance.created_at,
        sla_due_at=grievance.sla_due_at,
        policy_sla_days=grievance.policy_sla_days,
        now_utc=now_utc,
    )
    r2 = calculate_sla_status(
        created_at=grievance.created_at,
        sla_due_at=grievance.sla_due_at,
        policy_sla_days=grievance.policy_sla_days,
        now_utc=now_utc,
    )
    assert r1 == r2
    assert grievance.__dict__ == snapshot

    with pytest.raises(FrozenInstanceError):
        r1.risk_level = SlaRiskLevel.BREACHED  # type: ignore[misc]
