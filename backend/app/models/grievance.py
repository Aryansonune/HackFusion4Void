"""ORM model and canonical lifecycle enums for citizen grievances."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class GrievanceStatus(str, Enum):
    """Canonical Phase 3 grievance lifecycle statuses."""

    SUBMITTED = "SUBMITTED"
    UNDER_HUMAN_REVIEW = "UNDER_HUMAN_REVIEW"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"
    CLOSED = "CLOSED"
    DISPUTED = "DISPUTED"
    REOPENED = "REOPENED"


class GrievancePriority(str, Enum):
    """Supported grievance priority levels."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class GrievanceLanguage(str, Enum):
    """Supported citizen complaint input languages across all 10 Phase 4.2 languages and mixed."""

    EN = "en"
    HI = "hi"
    MR = "mr"
    KN = "kn"
    TE = "te"
    BHO = "bho"
    GU = "gu"
    BN = "bn"
    TA = "ta"
    FR = "fr"
    MIXED = "mixed"


class ResolutionActor(str, Enum):
    """Authorized actors recorded on grievance resolution or closure."""

    HUMAN_OFFICER = "HUMAN_OFFICER"
    ADMIN_SUPERVISOR = "ADMIN_SUPERVISOR"
    AI_SYSTEM = "AI_SYSTEM"


class LocationSource(str, Enum):
    """Explicit provenance of incident location coordinates/address."""

    GPS_AUTO = "GPS_AUTO"
    MANUAL = "MANUAL"


class Grievance(Base):
    """Individual citizen grievance with immutable Category Master snapshot and idempotency."""

    __tablename__ = "grievances"
    __table_args__ = (
        UniqueConstraint(
            "citizen_user_id",
            "idempotency_key",
            name="uq_grievances_citizen_idempotency_key",
        ),
        CheckConstraint("citizen_confirmed IS TRUE", name="citizen_confirmed_required"),
        CheckConstraint(
            "input_language IN ('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed')",
            name="valid_input_language",
        ),
        CheckConstraint("policy_sla_days > 0", name="policy_sla_days_positive"),
        CheckConstraint("reopened_count >= 0", name="reopened_count_non_negative"),
        CheckConstraint(
            "length(idempotency_request_hash) = 64",
            name="idempotency_hash_sha256_len",
        ),
        CheckConstraint("sla_due_at > created_at", name="sla_due_after_created"),
        CheckConstraint(
            "status IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', "
            "'IN_PROGRESS', 'RESOLVED', 'REJECTED', 'CLOSED', 'DISPUTED', 'REOPENED')",
            name="valid_status",
        ),
        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="valid_priority",
        ),
        CheckConstraint(
            "policy_routing_mode IN ('HUMAN_REVIEW_REQUIRED', 'STANDARD_ELIGIBLE')",
            name="valid_policy_routing_mode",
        ),
        CheckConstraint(
            "resolution_actor IS NULL OR resolution_actor IN "
            "('HUMAN_OFFICER', 'ADMIN_SUPERVISOR', 'AI_SYSTEM')",
            name="valid_resolution_actor",
        ),
        CheckConstraint(
            "NOT (policy_requires_human_review IS TRUE AND status = 'SUBMITTED')",
            name="human_review_not_submitted",
        ),
        CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND policy_requires_human_review IS FALSE)",
            name="protected_requires_human_review",
        ),
        CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND policy_auto_close_allowed IS TRUE)",
            name="protected_disallows_auto_close",
        ),
        CheckConstraint(
            "(policy_auto_close_allowed IS FALSE) OR "
            "(policy_auto_resolution_allowed IS TRUE "
            "AND policy_sensitive IS FALSE AND policy_identity_hiding IS FALSE)",
            name="auto_close_requires_unprotected_policy",
        ),
        CheckConstraint(
            "(policy_requires_human_review IS TRUE AND policy_routing_mode = 'HUMAN_REVIEW_REQUIRED') "
            "OR (policy_requires_human_review IS FALSE AND policy_routing_mode = 'STANDARD_ELIGIBLE')",
            name="routing_mode_matches_human_review",
        ),
        CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND ai_auto_closed IS TRUE)",
            name="protected_never_ai_auto_closed",
        ),
        CheckConstraint(
            "NOT (ai_auto_closed IS TRUE AND policy_auto_close_allowed IS FALSE)",
            name="ai_auto_closed_respects_policy",
        ),
        CheckConstraint(
            "NOT (status IN ('CLOSED', 'REJECTED') AND resolution_actor = 'AI_SYSTEM')",
            name="ai_never_closes_or_rejects",
        ),
        CheckConstraint(
            "NOT (status = 'REJECTED' AND ai_auto_closed IS TRUE)",
            name="rejected_never_ai_auto_closed",
        ),
    )

    grievance_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    citizen_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_grievances_citizen_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    complaint_text: Mapped[str] = mapped_column(Text, nullable=False)
    input_language: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=sa.text("'en'"),
        default=GrievanceLanguage.EN.value,
    )
    broad_location_taluka: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        index=True,
    )
    broad_location_locality: Mapped[str] = mapped_column(String(128), nullable=False)
    location_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    reverse_geocoded_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    citizen_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.true(),
        default=True,
    )

    category_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_grievances_category",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_grievances_department",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    # Immutable submission-time Category Master policy snapshot
    policy_category: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_subcategory: Mapped[str] = mapped_column(String(255), nullable=False)
    policy_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_department_name: Mapped[str] = mapped_column(String(255), nullable=False)
    policy_sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    policy_identity_hiding: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_default_priority: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_auto_resolution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_auto_close_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_routing_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_note: Mapped[str] = mapped_column(Text, nullable=False)

    # Mutable lifecycle and resolution fields (for Increment 4)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(32), nullable=False)
    resolution_actor: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_auto_closed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.false(),
        default=False,
    )
    resolution_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    reopened_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=sa.text("0"),
        default=0,
    )

    # Anchored timestamps and citizen-scoped idempotency
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        index=True,
    )
    sla_due_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
