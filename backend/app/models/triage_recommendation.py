"""ORM model for persisted Phase 4.3 intelligent triage and department routing recommendations."""

from datetime import datetime
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class GrievanceTriageRecommendation(Base):
    """Auditable AI + deterministic-policy triage recommendation linked to a citizen grievance."""

    __tablename__ = "grievance_triage_recommendations"
    __table_args__ = (
        CheckConstraint(
            "ai_priority IN ('P1', 'P2', 'P3')",
            name="valid_triage_ai_priority",
        ),
        CheckConstraint(
            "effective_priority IN ('P1', 'P2', 'P3')",
            name="valid_triage_effective_priority",
        ),
        CheckConstraint(
            "ai_confidence >= 0.0 AND ai_confidence <= 1.0",
            name="valid_triage_ai_confidence",
        ),
        CheckConstraint(
            "review_status IN ('PENDING_REVIEW', 'ACCEPTED', 'MODIFIED', 'REJECTED')",
            name="valid_triage_review_status",
        ),
        CheckConstraint(
            "NOT (fallback_used IS TRUE AND requires_human_review IS FALSE)",
            name="triage_fallback_requires_review",
        ),
        Index(
            "ix_grievance_triage_grievance_created",
            "grievance_id",
            "created_at",
        ),
    )

    triage_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_triage_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    requested_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_triage_requested_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    # AI proposal fields (nullable if fallback was activated)
    ai_category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_department_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_priority: Mapped[str] = mapped_column(String(8), nullable=False)
    ai_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    ai_model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ai_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Effective post-guardrail triage decision
    effective_category_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_triage_effective_category",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    effective_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_triage_effective_department",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    effective_priority: Mapped[str] = mapped_column(String(8), nullable=False)
    reasoning_summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False)
    review_reasons_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    recommended_next_step: Mapped[str] = mapped_column(Text, nullable=False)
    policy_guardrail_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False)

    # Human reviewer workflow fields
    review_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="PENDING_REVIEW",
    )
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_triage_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reviewer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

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
