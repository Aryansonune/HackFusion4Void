"""ORM model for Phase 4.6 persistent mock SLA escalation dispatches."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class SlaEscalationActionType(str, Enum):
    """Supported deterministic mock escalation action types."""

    SLA_ESCALATION = "SLA_ESCALATION"


class SlaEscalationStatus(str, Enum):
    """Lifecycle status of an escalation dispatch record (independent of grievance status)."""

    ACTIVE = "ACTIVE"
    RESOLVED = "RESOLVED"


class SlaDispatchOutcome(str, Enum):
    """Outcome recorded for simulated mock webhook dispatch."""

    MOCK_DISPATCHED = "MOCK_DISPATCHED"


class SlaEscalation(Base):
    """Persistent, PII-free record of a mock SLA escalation preventing duplicate active dispatches."""

    __tablename__ = "sla_escalations"
    __table_args__ = (
        CheckConstraint(
            "action_type IN ('SLA_ESCALATION')",
            name="valid_sla_esc_action_type",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'RESOLVED')",
            name="valid_sla_esc_status",
        ),
        CheckConstraint(
            "risk_level IN ('NORMAL', 'AT_RISK', 'HIGH_BREACH_RISK', 'BREACHED')",
            name="valid_sla_esc_risk_level",
        ),
        CheckConstraint(
            "is_mock_dispatch IS TRUE",
            name="sla_esc_mock_only",
        ),
        CheckConstraint(
            "dispatch_outcome IN ('MOCK_DISPATCHED')",
            name="valid_sla_esc_outcome",
        ),
        Index(
            "uq_sla_escalations_one_active",
            "grievance_id",
            "action_type",
            unique=True,
            sqlite_where=sa.text("status = 'ACTIVE'"),
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        Index("ix_sla_escalations_dept_status", "department_id", "status"),
    )

    escalation_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_sla_esc_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_sla_esc_department",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SlaEscalationActionType.SLA_ESCALATION.value,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SlaEscalationStatus.ACTIVE.value,
    )
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False)
    mock_webhook_id: Mapped[str] = mapped_column(String(64), nullable=False)
    is_mock_dispatch: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.true(),
        default=True,
    )
    dispatch_outcome: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SlaDispatchOutcome.MOCK_DISPATCHED.value,
    )
    triggered_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_sla_esc_triggered_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
