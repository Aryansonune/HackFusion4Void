"""ORM model for grievance officer assignments with immutable provenance."""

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
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class AssignmentActorType(str, Enum):
    """Authorized actors allowed to create a grievance assignment."""

    ADMIN = "ADMIN"
    AI_SYSTEM = "AI_SYSTEM"


class AssignmentEndedReason(str, Enum):
    """Canonical reasons an active officer assignment was terminated."""

    REASSIGNED = "REASSIGNED"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"
    DISPUTE_REOPENED = "DISPUTE_REOPENED"
    OFFICER_DEACTIVATED = "OFFICER_DEACTIVATED"
    OFFICER_DEMOTED = "OFFICER_DEMOTED"
    OFFICER_DEPT_CHANGED = "OFFICER_DEPT_CHANGED"
    CLEARANCE_REVOKED = "CLEARANCE_REVOKED"


class GrievanceAssignment(Base):
    """Immutable-identity officer assignment record; at most one active per grievance."""

    __tablename__ = "grievance_assignments"
    __table_args__ = (
        Index(
            "uq_grievance_assignments_one_active",
            "grievance_id",
            unique=True,
            postgresql_where=sa.text("is_active IS TRUE"),
            sqlite_where=sa.text("is_active = 1"),
        ),
        CheckConstraint(
            "assigned_by_actor_type IN ('ADMIN', 'AI_SYSTEM')",
            name="valid_assigned_by_actor_type",
        ),
        CheckConstraint(
            "(assigned_by_actor_type = 'AI_SYSTEM' AND assigned_by_user_id IS NULL) "
            "OR (assigned_by_actor_type = 'ADMIN' AND assigned_by_user_id IS NOT NULL)",
            name="assigned_by_actor_consistency",
        ),
        CheckConstraint(
            "ended_reason IS NULL OR ended_reason IN ("
            "'REASSIGNED', 'RESOLVED', 'REJECTED', 'DISPUTE_REOPENED', "
            "'OFFICER_DEACTIVATED', 'OFFICER_DEMOTED', 'OFFICER_DEPT_CHANGED', "
            "'CLEARANCE_REVOKED')",
            name="valid_ended_reason",
        ),
        CheckConstraint(
            "(is_active IS TRUE AND ended_at IS NULL AND ended_reason IS NULL AND ended_by_user_id IS NULL) "
            "OR (is_active IS FALSE AND ended_at IS NOT NULL AND ended_at >= assigned_at "
            "AND ended_reason IS NOT NULL)",
            name="active_ended_consistency",
        ),
    )

    assignment_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_assignments_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    officer_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_assignments_officer_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_assignments_department",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    assigned_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_assignments_assigned_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    assigned_by_actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    assignment_reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.true(),
        default=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
    ended_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_assignments_ended_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    ended_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
