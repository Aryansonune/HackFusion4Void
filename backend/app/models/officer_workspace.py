"""ORM models for Phase 4.16 Officer Workspace: acknowledgments, notes, evidence, and pins."""

from datetime import datetime
from enum import Enum
import uuid

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class OfficerNoteType(str, Enum):
    """Supported internal officer note categories (never exposed to citizens)."""

    INTERNAL_NOTE = "INTERNAL_NOTE"
    CLARIFICATION_REQUEST = "CLARIFICATION_REQUEST"
    DISPUTE_FINDING = "DISPUTE_FINDING"


class OfficerAcknowledgment(Base):
    """Tracks explicit officer acknowledgment of an assigned grievance."""

    __tablename__ = "officer_acknowledgments"

    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("grievances.grievance_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    officer_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    acknowledged_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )


class OfficerCaseNote(Base):
    """Officer investigation findings, clarification requests, and dispute notes."""

    __tablename__ = "officer_case_notes"
    __table_args__ = (
        CheckConstraint(
            "note_type IN ('INTERNAL_NOTE', 'CLARIFICATION_REQUEST', 'DISPUTE_FINDING')",
            name="valid_officer_note_type",
        ),
    )

    note_id: Mapped[str] = mapped_column(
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
    officer_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    note_type: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        index=True,
    )


class GrievanceEvidence(Base):
    """Secure evidence attachment metadata (never exposes direct filesystem paths)."""

    __tablename__ = "grievance_evidence"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="evidence_size_positive"),
        Index("ix_grievance_evidence_uploaded_by", "uploaded_by_user_id"),
    )

    evidence_id: Mapped[str] = mapped_column(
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
    uploaded_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )


class OfficerPin(Base):
    """Officer-scoped pinned grievances persisted in database."""

    __tablename__ = "officer_pins"
    __table_args__ = (
        UniqueConstraint("grievance_id", "officer_user_id", name="uq_officer_pin_pair"),
    )

    pin_id: Mapped[str] = mapped_column(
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
    officer_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
