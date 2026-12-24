"""Phase 4.13 Controlled Workflow Automation ORM models."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class AutomationTaskType(str, Enum):
    """Bounded deterministic officer task categories."""

    EVIDENCE_FOLLOW_UP = "EVIDENCE_FOLLOW_UP"
    RECOMMENDATION_REVIEW = "RECOMMENDATION_REVIEW"
    COMMUNICATION_REVIEW = "COMMUNICATION_REVIEW"
    SLA_FOLLOW_UP = "SLA_FOLLOW_UP"
    ESCALATION_REVIEW = "ESCALATION_REVIEW"


class AutomationTaskStatus(str, Enum):
    """Lifecycle states of a deterministic automation task."""

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class AutomationActionType(str, Enum):
    """Explicitly bounded registry of approval-gated automation actions."""

    CREATE_FOLLOW_UP_TASK = "CREATE_FOLLOW_UP_TASK"
    RECOMMEND_ESCALATION = "RECOMMEND_ESCALATION"
    REQUEST_MISSING_EVIDENCE = "REQUEST_MISSING_EVIDENCE"
    RECOMMEND_CITIZEN_UPDATE = "RECOMMEND_CITIZEN_UPDATE"
    PREPARE_WORKFLOW_CONTINUATION = "PREPARE_WORKFLOW_CONTINUATION"
    RECOMMEND_OFFICER_ASSIGNMENT = "RECOMMEND_OFFICER_ASSIGNMENT"


class ActionProposalStatus(str, Enum):
    """Approval and execution lifecycle states of an action proposal."""

    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


class AutomationTask(Base):
    """Deterministic, idempotent officer task created by explicit rules."""

    __tablename__ = "automation_tasks"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_automation_tasks_idem"),
        CheckConstraint(
            "status IN ('OPEN', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
            name="ck_automation_tasks_status",
        ),
        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_automation_tasks_priority",
        ),
        Index("ix_automation_tasks_grievance_status", "grievance_id", "status"),
        Index("ix_automation_tasks_dept_status", "department_id", "status"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assigned_officer_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(16), nullable=False)
    explanation: Mapped[str] = mapped_column(String(500), nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=AutomationTaskStatus.OPEN.value,
    )
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class AutomationActionProposal(Base):
    """Approval-gated high-impact automation action proposal."""

    __tablename__ = "automation_action_proposals"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_automation_proposals_idem"),
        CheckConstraint(
            "status IN ('PROPOSED', 'APPROVED', 'REJECTED', 'EXECUTED', 'FAILED')",
            name="ck_automation_proposals_status",
        ),
        Index("ix_automation_proposals_grievance_status", "grievance_id", "status"),
        Index("ix_automation_proposals_dept_status", "department_id", "status"),
    )

    proposal_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    context_json: Mapped[dict] = mapped_column(_json_type(), nullable=False, default=dict)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ActionProposalStatus.PROPOSED.value,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    proposed_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    review_comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    executed_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    execution_outcome: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class AutomationExecutionEvent(Base):
    """Append-only history of deterministic rule evaluations and action lifecycle."""

    __tablename__ = "automation_execution_events"
    __table_args__ = (
        Index("ix_automation_events_grievance_created", "grievance_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    proposal_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(_json_type(), nullable=False, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
