"""Phase 4.12 LangGraph workflow run, checkpoint, and stage event ORM models."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class WorkflowStatus(str, Enum):
    """Lifecycle states of a LangGraph grievance orchestration run."""

    RUNNING = "RUNNING"
    WAITING_FOR_REVIEW = "WAITING_FOR_REVIEW"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class WorkflowStage(str, Enum):
    """Ordered logical stages of the grievance orchestration graph."""

    INITIALIZE = "INITIALIZE"
    TRIAGE = "TRIAGE"
    DUPLICATE_DETECTION = "DUPLICATE_DETECTION"
    KNOWLEDGE_RETRIEVAL = "KNOWLEDGE_RETRIEVAL"
    INVESTIGATION_CONTEXT = "INVESTIGATION_CONTEXT"
    RECOMMENDATION = "RECOMMENDATION"
    COMMUNICATION_DRAFT = "COMMUNICATION_DRAFT"
    COMPLETION = "COMPLETION"


class WorkflowApprovalGate(str, Enum):
    """Explicit human decision boundaries where the graph must pause."""

    RECOMMENDATION_REVIEW = "RECOMMENDATION_REVIEW"
    COMMUNICATION_APPROVAL = "COMMUNICATION_APPROVAL"


class WorkflowStageStatus(str, Enum):
    """Per-stage execution outcomes recorded in workflow_stage_events."""

    STARTED = "STARTED"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    WARNING = "WARNING"
    WAITING_FOR_REVIEW = "WAITING_FOR_REVIEW"
    FAILED = "FAILED"


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


class WorkflowRun(Base):
    """Persistent orchestration run record linked to a grievance and LangGraph thread."""

    __tablename__ = "workflow_runs"

    __table_args__ = (
        CheckConstraint(
            "workflow_status IN ('RUNNING', 'WAITING_FOR_REVIEW', 'COMPLETED', "
            "'COMPLETED_WITH_WARNINGS', 'FAILED', 'CANCELLED')",
            name="ck_workflow_runs_status",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_workflow_runs_retry_nonneg",
        ),
        Index("ix_workflow_runs_grievance_status", "grievance_id", "workflow_status"),
        Index("ix_workflow_runs_dept_status", "department_id", "workflow_status"),
        Index("ix_workflow_runs_grievance_idem", "grievance_id", "idempotency_key"),
    )

    workflow_run_id: Mapped[str] = mapped_column(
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
    initiated_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    workflow_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=WorkflowStatus.RUNNING.value,
    )
    current_stage: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default=WorkflowStage.INITIALIZE.value,
    )
    pending_human_approval: Mapped[str | None] = mapped_column(String(40), nullable=True)
    completed_stages_json: Mapped[list] = mapped_column(
        _json_type(),
        nullable=False,
        default=list,
    )
    failed_stage: Mapped[str | None] = mapped_column(String(40), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    safe_error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recommendation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    communication_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    state_snapshot_json: Mapped[dict] = mapped_column(
        _json_type(),
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class WorkflowCheckpoint(Base):
    """Durable database-backed LangGraph checkpoint storage (SQLite and PostgreSQL)."""

    __tablename__ = "workflow_checkpoints"

    __table_args__ = (
        Index("ix_workflow_checkpoints_thread_ns", "thread_id", "checkpoint_ns"),
    )

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(64), primary_key=True, default="")
    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checkpoint_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checkpoint_payload: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        _json_type(),
        nullable=False,
        default=dict,
    )
    writes_json: Mapped[list] = mapped_column(
        _json_type(),
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )


class WorkflowStageEvent(Base):
    """Safe, structured execution history entry for a workflow stage."""

    __tablename__ = "workflow_stage_events"

    __table_args__ = (
        Index("ix_workflow_stage_events_run_started", "workflow_run_id", "started_at"),
    )

    event_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    workflow_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_runs.workflow_run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_name: Mapped[str] = mapped_column(String(40), nullable=False)
    stage_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(
        _json_type(),
        nullable=False,
        default=dict,
    )
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
