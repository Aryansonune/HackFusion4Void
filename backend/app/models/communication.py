"""ORM model for Phase 4.11 Citizen Communication Intelligence."""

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
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class CommunicationType(str, Enum):
    """Supported citizen communication categories."""

    STATUS_UPDATE = "STATUS_UPDATE"
    CLARIFICATION_REQUEST = "CLARIFICATION_REQUEST"
    RESOLUTION_NOTICE = "RESOLUTION_NOTICE"
    ESCALATION_NOTICE = "ESCALATION_NOTICE"


class CommunicationLanguage(str, Enum):
    """Supported citizen communication output languages."""

    EN = "en"
    HI = "hi"
    MR = "mr"


class CommunicationStatus(str, Enum):
    """Human-in-the-loop review and dispatch lifecycle for citizen communications."""

    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    NEEDS_REVISION = "NEEDS_REVISION"
    QUEUED = "QUEUED"
    SENT = "SENT"
    FAILED = "FAILED"


class CommunicationDeliveryStatus(str, Enum):
    """Honest delivery status distinguishing mock vs real provider states."""

    NOT_SENT = "NOT_SENT"
    QUEUED = "QUEUED"
    MOCK_DELIVERED = "MOCK_DELIVERED"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"


class CitizenCommunication(Base):
    """Evidence-grounded, officer-reviewed citizen communication record."""

    __tablename__ = "citizen_communications"
    __table_args__ = (
        CheckConstraint(
            "communication_type IN ('STATUS_UPDATE', 'CLARIFICATION_REQUEST', 'RESOLUTION_NOTICE', 'ESCALATION_NOTICE')",
            name="valid_comm_type",
        ),
        CheckConstraint(
            "language IN ('en', 'hi', 'mr')",
            name="valid_comm_language",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_REVISION', 'QUEUED', 'SENT', 'FAILED')",
            name="valid_comm_status",
        ),
        CheckConstraint(
            "delivery_status IN ('NOT_SENT', 'QUEUED', 'MOCK_DELIVERED', 'DELIVERED', 'FAILED')",
            name="valid_comm_delivery_status",
        ),
        CheckConstraint(
            "(status IN ('APPROVED', 'QUEUED', 'SENT', 'FAILED') AND final_content IS NOT NULL AND reviewed_by_user_id IS NOT NULL AND approved_at IS NOT NULL) "
            "OR (status IN ('REJECTED', 'NEEDS_REVISION') AND reviewed_by_user_id IS NOT NULL) "
            "OR (status IN ('DRAFT', 'PENDING_REVIEW'))",
            name="comm_review_consistency",
        ),
        Index("ix_citizen_comm_grievance_created", "grievance_id", "created_at"),
        Index("ix_citizen_comm_status", "status"),
    )

    communication_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_comm_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    communication_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CommunicationType.STATUS_UPDATE.value,
    )
    language: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        default=CommunicationLanguage.EN.value,
    )
    draft_content: Mapped[str] = mapped_column(Text, nullable=False)
    final_content: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_context_json: Mapped[dict] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
    )
    verified_facts_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )

    ai_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CommunicationStatus.DRAFT.value,
    )
    delivery_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CommunicationDeliveryStatus.NOT_SENT.value,
    )
    delivery_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivery_reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivery_error_sanitized: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_comm_created_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_comm_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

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
