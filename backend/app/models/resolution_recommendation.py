"""ORM model for Phase 4.9 Grounded Resolution Recommendation records and review workflow."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class RecommendationStatus(str, Enum):
    """Explicit human-in-the-loop officer review lifecycle for AI recommendations."""

    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    NEEDS_REVISION = "NEEDS_REVISION"


class ResolutionRecommendation(Base):
    """Evidence-grounded, advisory-only resolution recommendation awaiting officer review."""

    __tablename__ = "resolution_recommendations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_REVISION')",
            name="valid_rec_status",
        ),
        CheckConstraint(
            "advisory_only IS TRUE",
            name="rec_advisory_only_required",
        ),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="valid_rec_confidence",
        ),
        CheckConstraint(
            "invalid_citations_rejected >= 0",
            name="valid_rec_invalid_citations",
        ),
        CheckConstraint(
            "retrieval_mode IN ('KEYWORD_ONLY_PGVECTOR_UNAVAILABLE', 'HYBRID_PGVECTOR')",
            name="valid_rec_retrieval_mode",
        ),
        CheckConstraint(
            "(status IN ('APPROVED', 'REJECTED', 'NEEDS_REVISION') AND reviewed_by_user_id IS NOT NULL AND reviewed_at IS NOT NULL) "
            "OR (status IN ('DRAFT', 'PENDING_REVIEW'))",
            name="rec_review_fields_consistency",
        ),
        Index("ix_res_rec_grievance_created", "grievance_id", "created_at"),
        Index("ix_res_rec_status", "status"),
    )

    recommendation_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_res_rec_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    requested_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_res_rec_requested_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=RecommendationStatus.PENDING_REVIEW.value,
    )
    advisory_only: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=sa.true(),
    )
    retrieval_mode: Mapped[str] = mapped_column(String(48), nullable=False)
    insufficient_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflicting_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invalid_citations_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    recommended_next_action: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    uncertainty_note: Mapped[str] = mapped_column(Text, nullable=False)

    ai_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Structured evidence, gaps, and uncertainty attribution (JSONB on PG, JSON on SQLite)
    sop_references_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    retrieved_evidence_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    cited_chunk_ids_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    supporting_evidence_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    evidence_gaps_json: Mapped[dict] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
    )
    facts_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    claims_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    assumptions_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    risks_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    alternative_actions_json: Mapped[list] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )

    # Officer review metadata
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_res_rec_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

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
