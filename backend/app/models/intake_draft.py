"""ORM models and enums for Phase 4.2 multilingual conversational intake drafts and turns."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now

INTAKE_LANGUAGE_CODES: tuple[str, ...] = (
    "en",
    "hi",
    "mr",
    "kn",
    "te",
    "bho",
    "gu",
    "bn",
    "ta",
    "fr",
    "mixed",
    "uncertain",
)
CONFIRMED_LANGUAGE_CODES: tuple[str, ...] = (
    "en",
    "hi",
    "mr",
    "kn",
    "te",
    "bho",
    "gu",
    "bn",
    "ta",
    "fr",
    "mixed",
)


class IntakeDraftStatus(str, Enum):
    """Lifecycle states of a citizen-owned intake conversation draft."""

    ACTIVE = "ACTIVE"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    CONFIRMED_SUBMITTED = "CONFIRMED_SUBMITTED"
    ABANDONED = "ABANDONED"


class IntakeTurnRole(str, Enum):
    """Author of a conversational intake turn."""

    CITIZEN = "CITIZEN"
    ASSISTANT = "ASSISTANT"


class IntakeModality(str, Enum):
    """Input modality recorded for a conversational intake turn."""

    TEXT = "TEXT"
    VOICE = "VOICE"
    EDIT = "EDIT"


class IntakeUrgencyLevel(str, Enum):
    """Advisory AI-suggested urgency level (never directly sets DB grievance priority)."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"
    UNCERTAIN = "UNCERTAIN"


class IntakeDraft(Base):
    """Citizen-scoped conversational intake draft persisted prior to explicit submission."""

    __tablename__ = "intake_drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'READY_FOR_REVIEW', 'CONFIRMED_SUBMITTED', 'ABANDONED')",
            name="valid_intake_draft_status",
        ),
        CheckConstraint("turn_count >= 0", name="intake_turn_count_non_negative"),
        CheckConstraint(
            "detected_language IN ('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed', 'uncertain')",
            name="valid_intake_detected_language",
        ),
        CheckConstraint(
            "citizen_confirmed_language IS NULL OR citizen_confirmed_language IN "
            "('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed')",
            name="valid_intake_confirmed_language",
        ),
        CheckConstraint(
            "language_confidence IS NULL OR (language_confidence >= 0.0 AND language_confidence <= 1.0)",
            name="valid_intake_language_confidence",
        ),
        CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence >= 0.0 AND extraction_confidence <= 1.0)",
            name="valid_intake_extraction_confidence",
        ),
        CheckConstraint(
            "suggested_urgency IS NULL OR suggested_urgency IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'UNCERTAIN')",
            name="valid_intake_suggested_urgency",
        ),
        CheckConstraint(
            "(status != 'CONFIRMED_SUBMITTED') OR (submitted_grievance_id IS NOT NULL AND confirmed_at IS NOT NULL)",
            name="confirmed_draft_requires_grievance_link",
        ),
        UniqueConstraint("submitted_grievance_id", name="uq_intake_drafts_submitted_grievance"),
        Index("ix_intake_drafts_citizen_updated", "citizen_user_id", "updated_at"),
    )

    draft_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    citizen_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_intake_drafts_citizen_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntakeDraftStatus.ACTIVE.value,
    )
    turn_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    candidate_category_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_intake_drafts_category",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    complaint_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    transcript_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_language: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="uncertain",
    )
    language_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    language_uncertainty_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    citizen_confirmed_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    broad_location_taluka: Mapped[str | None] = mapped_column(String(128), nullable=True)
    broad_location_locality: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location_district: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location_state: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location_uncertainty_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suggested_urgency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    urgency_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    missing_details_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    clarification_questions_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    uncertainties_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    submitted_grievance_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_intake_drafts_submitted_grievance",
            ondelete="RESTRICT",
        ),
        nullable=True,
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
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )


class IntakeTurn(Base):
    """Append-only conversation turn associated with a citizen's intake draft."""

    __tablename__ = "intake_turns"
    __table_args__ = (
        CheckConstraint("turn_index >= 1", name="intake_turn_index_positive"),
        CheckConstraint(
            "role IN ('CITIZEN', 'ASSISTANT')",
            name="valid_intake_turn_role",
        ),
        CheckConstraint(
            "input_modality IN ('TEXT', 'VOICE', 'EDIT')",
            name="valid_intake_turn_modality",
        ),
        CheckConstraint(
            "detected_language IS NULL OR detected_language IN "
            "('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed', 'uncertain')",
            name="valid_intake_turn_language",
        ),
        CheckConstraint(
            "audio_duration_seconds IS NULL OR audio_duration_seconds >= 0.0",
            name="valid_intake_turn_audio_duration",
        ),
        UniqueConstraint("draft_id", "turn_index", name="uq_intake_turns_draft_turn_index"),
    )

    turn_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    draft_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "intake_drafts.draft_id",
            name="fk_intake_turns_draft",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    input_modality: Mapped[str] = mapped_column(String(16), nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    transcript_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    audio_mime_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    audio_duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    speech_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
