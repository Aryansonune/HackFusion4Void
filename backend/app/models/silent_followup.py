"""ORM models for Silent Citizen follow-up tracking and idempotent reminder events."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now

_JSON_VARIANT = sa.JSON().with_variant(JSONB(), "postgresql")


class FollowupKind(str, Enum):
    """Reason a citizen response or confirmation is currently missing."""

    DRAFT_INCOMPLETE = "DRAFT_INCOMPLETE"
    CLARIFICATION = "CLARIFICATION"
    RESOLUTION_CONFIRMATION = "RESOLUTION_CONFIRMATION"


class FollowupStatus(str, Enum):
    """Current follow-up state (never implies citizen consent or auto-closure)."""

    AWAITING_REPLY = "AWAITING_REPLY"
    FLAGGED_FOR_HUMAN = "FLAGGED_FOR_HUMAN"
    HUMAN_ACKNOWLEDGED = "HUMAN_ACKNOWLEDGED"
    CLOSED_BY_EXPLICIT_ACTION = "CLOSED_BY_EXPLICIT_ACTION"


class CitizenFollowupState(Base):
    """Per-draft or per-grievance silence/reminder state (never auto-closes on silence)."""

    __tablename__ = "citizen_followup_states"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('DRAFT_INCOMPLETE', 'CLARIFICATION', 'RESOLUTION_CONFIRMATION')",
            name="valid_followup_kind",
        ),
        CheckConstraint(
            "status IN ('AWAITING_REPLY', 'FLAGGED_FOR_HUMAN', 'HUMAN_ACKNOWLEDGED', 'CLOSED_BY_EXPLICIT_ACTION')",
            name="valid_followup_status",
        ),
        CheckConstraint("reminder_count >= 0", name="followup_reminder_count_non_negative"),
        CheckConstraint(
            "(grievance_id IS NOT NULL) OR (draft_id IS NOT NULL)",
            name="followup_requires_target",
        ),
        UniqueConstraint("target_key", name="uq_citizen_followup_target_key"),
        Index("ix_followup_status_flagged", "status", "flagged_for_human"),
        Index("ix_followup_citizen_user", "citizen_user_id"),
    )

    followup_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    target_key: Mapped[str] = mapped_column(String(128), nullable=False)
    citizen_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    grievance_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    draft_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("intake_drafts.draft_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(40), nullable=False, default=FollowupStatus.AWAITING_REPLY.value
    )
    awaiting_since: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_reminder_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    flagged_for_human: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    flagged_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    closure_blocked_no_consent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    acknowledged_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, server_default=func.now(), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class CitizenFollowupEvent(Base):
    """Idempotent log of reminders and human-attention escalations fired by the sweep service."""

    __tablename__ = "citizen_followup_events"
    __table_args__ = (
        UniqueConstraint("event_key", name="uq_citizen_followup_event_key"),
        Index("ix_followup_events_followup_created", "followup_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    followup_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("citizen_followup_states.followup_id", ondelete="CASCADE"),
        nullable=False,
    )
    event_key: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, server_default=func.now(), default=utc_now
    )
