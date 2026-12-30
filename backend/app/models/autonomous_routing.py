"""ORM models for Phase 4.17 Autonomous Assignment, Exceptions, Notifications, and Cross-Dept Sub-Tasking."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now

_JSON_VARIANT = sa.JSON().with_variant(JSONB(), "postgresql")


class ExceptionReasonCode(str, Enum):
    """Canonical reasons autonomous assignment could not assign an officer."""

    NO_ACTIVE_OFFICER = "NO_ACTIVE_OFFICER"
    NO_SENSITIVE_CLEARED_OFFICER = "NO_SENSITIVE_CLEARED_OFFICER"
    NO_AVAILABLE_OFFICER = "NO_AVAILABLE_OFFICER"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    PIPELINE_ERROR = "PIPELINE_ERROR"


class ExceptionStatus(str, Enum):
    """Lifecycle states for assignment exceptions."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class AssignmentDecision(Base):
    """Full explainable AI_SYSTEM assignment decision and pipeline execution trace."""

    __tablename__ = "assignment_decisions"

    decision_id: Mapped[str] = mapped_column(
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
    actor_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="AI_SYSTEM",
    )
    model_or_provider: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="deterministic_policy",
    )
    classification_confidence: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=1.0,
    )
    original_category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    recommended_category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    final_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    secondary_department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    policy_decision: Mapped[str] = mapped_column(String(64), nullable=False)
    selected_officer_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    selected_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    eligible_candidates_json: Mapped[list[dict]] = mapped_column(
        _JSON_VARIANT,
        nullable=False,
        default=list,
    )
    ineligible_candidates_json: Mapped[list[dict]] = mapped_column(
        _JSON_VARIANT,
        nullable=False,
        default=list,
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    execution_result: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_trace_json: Mapped[list[dict]] = mapped_column(
        _JSON_VARIANT,
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        index=True,
    )


class AssignmentException(Base):
    """Persistent exception queue when autonomous assignment cannot select an eligible officer."""

    __tablename__ = "assignment_exceptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'RESOLVED', 'DISMISSED')",
            name="valid_assignment_exception_status",
        ),
    )

    exception_id: Mapped[str] = mapped_column(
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
    department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_detail: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ExceptionStatus.OPEN.value,
        index=True,
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class SystemNotification(Base):
    """Persistent in-app notification events for Officers and Admins."""

    __tablename__ = "system_notifications"

    notification_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    recipient_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    recipient_role: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    grievance_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    notification_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        _JSON_VARIANT,
        nullable=False,
        default=dict,
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        index=True,
    )


class CrossDepartmentTask(Base):
    """Linked secondary coordination task for dual-issue / cross-department grievances."""

    __tablename__ = "cross_department_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED')",
            name="valid_cross_dept_task_status",
        ),
    )

    subtask_id: Mapped[str] = mapped_column(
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
    primary_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=False,
    )
    secondary_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    secondary_category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    issue_summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    assigned_officer_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=True,
    )
    # Extension 3: owner department, deadline, required flag and completion time.
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    current_department_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    is_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.true(),
        default=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    overdue_escalated_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )
    created_by_actor: Mapped[str] = mapped_column(String(32), nullable=False, default="AI_SYSTEM")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class AutonomousRoutingConfig(Base):
    """Configurable weights and enable/disable toggle for autonomous assignment."""

    __tablename__ = "autonomous_routing_config"

    config_key: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    auto_assignment_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    weight_workload: Mapped[float] = mapped_column(Float, nullable=False, default=0.35)
    weight_priority_load: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    weight_sla_risk: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    weight_expertise: Mapped[float] = mapped_column(Float, nullable=False, default=0.15)
    weight_jurisdiction: Mapped[float] = mapped_column(Float, nullable=False, default=0.10)
    designation_bonus: Mapped[float] = mapped_column(Float, nullable=False, default=0.05)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class OfficerRoutingProfile(Base):
    """Per-officer availability, jurisdiction, skills, and duty-officer designation."""

    __tablename__ = "officer_routing_profiles"

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    jurisdiction_area: Mapped[str | None] = mapped_column(String(128), nullable=True)
    skills_json: Mapped[list[str]] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    is_designated_duty_officer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class TaskDependency(Base):
    """Prerequisite link: ``task_id`` cannot start until ``depends_on_task_id`` is RESOLVED."""

    __tablename__ = "task_dependencies"
    __table_args__ = (
        CheckConstraint("task_id <> depends_on_task_id", name="task_dependency_not_self"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("cross_department_tasks.subtask_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    depends_on_task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("cross_department_tasks.subtask_id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )


class TaskTransferOutcome(str, Enum):
    """Result of a department hand-off attempt."""

    APPLIED = "APPLIED"
    BLOCKED_LOOP = "BLOCKED_LOOP"
    BLOCKED_LIMIT = "BLOCKED_LIMIT"


class TaskTransfer(Base):
    """Append-only history of every hand-off attempt, including blocked ones."""

    __tablename__ = "task_transfers"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('APPLIED', 'BLOCKED_LOOP', 'BLOCKED_LIMIT')",
            name="valid_task_transfer_outcome",
        ),
    )

    transfer_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("cross_department_tasks.subtask_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    from_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=False,
    )
    to_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("department_directory.department_id", ondelete="RESTRICT"),
        nullable=False,
    )
    transferred_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        index=True,
    )
