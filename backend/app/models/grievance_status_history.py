"""Append-only ORM model for grievance lifecycle status history and outcome snapshots."""

from datetime import datetime
from enum import Enum
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class HistoryActorType(str, Enum):
    """Actors recorded on append-only grievance status transitions."""

    CITIZEN = "CITIZEN"
    OFFICER = "OFFICER"
    ADMIN = "ADMIN"
    AI_SYSTEM = "AI_SYSTEM"


_STATUS_SQL_ENUM = (
    "'SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', "
    "'IN_PROGRESS', 'RESOLVED', 'REJECTED', 'CLOSED', 'DISPUTED', 'REOPENED'"
)


class GrievanceStatusHistory(Base):
    """Append-only status transition record preserving citizen summaries and exact outcomes."""

    __tablename__ = "grievance_status_history"
    __table_args__ = (
        CheckConstraint(
            f"from_status IS NULL OR from_status IN ({_STATUS_SQL_ENUM})",
            name="valid_from_status",
        ),
        CheckConstraint(
            f"to_status IN ({_STATUS_SQL_ENUM})",
            name="valid_to_status",
        ),
        CheckConstraint(
            "actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN', 'AI_SYSTEM')",
            name="valid_actor_type",
        ),
        CheckConstraint(
            "(actor_type = 'AI_SYSTEM' AND actor_user_id IS NULL) "
            "OR (actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN') AND actor_user_id IS NOT NULL)",
            name="actor_user_consistency",
        ),
        CheckConstraint(
            "outcome_actor IS NULL OR outcome_actor IN ('HUMAN_OFFICER', 'ADMIN_SUPERVISOR')",
            name="valid_outcome_actor",
        ),
        CheckConstraint(
            "(to_status IN ('RESOLVED', 'REJECTED') AND outcome_summary IS NOT NULL AND outcome_actor IS NOT NULL) "
            "OR (to_status NOT IN ('RESOLVED', 'REJECTED') AND outcome_summary IS NULL "
            "AND outcome_actor IS NULL AND outcome_at IS NULL)",
            name="outcome_snapshot_matches_status",
        ),
        CheckConstraint(
            "(to_status = 'RESOLVED' AND outcome_at IS NOT NULL) "
            "OR (to_status != 'RESOLVED' AND outcome_at IS NULL)",
            name="outcome_at_only_when_resolved",
        ),
    )

    history_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_status_history_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_status_history_actor_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    citizen_summary: Mapped[str] = mapped_column(Text, nullable=False)
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_actor: Mapped[str | None] = mapped_column(String(32), nullable=True)
    outcome_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        index=True,
    )
