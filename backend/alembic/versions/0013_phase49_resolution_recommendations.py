"""Create Phase 4.9 resolution_recommendations table for grounded advisory recommendations.

Revision ID: 0013_phase49_resolution_recommendations
Revises: 0012_phase48_pgvector_embeddings
Create Date: 2026-12-25 01:22:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0013_phase49_resolution_recommendations"
down_revision: Union[str, Sequence[str], None] = "0012_phase48_pgvector_embeddings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "resolution_recommendations",
        sa.Column("recommendation_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("requested_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "advisory_only",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("retrieval_mode", sa.String(length=48), nullable=False),
        sa.Column("insufficient_evidence", sa.Boolean(), nullable=False),
        sa.Column("conflicting_evidence", sa.Boolean(), nullable=False),
        sa.Column("invalid_citations_rejected", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("recommended_next_action", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("uncertainty_note", sa.Text(), nullable=False),
        sa.Column("ai_provider", sa.String(length=32), nullable=True),
        sa.Column("ai_model_name", sa.String(length=64), nullable=True),
        sa.Column("prompt_id", sa.String(length=64), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=True),
        sa.Column("sop_references_json", _json_type(), nullable=False),
        sa.Column("retrieved_evidence_json", _json_type(), nullable=False),
        sa.Column("cited_chunk_ids_json", _json_type(), nullable=False),
        sa.Column("supporting_evidence_json", _json_type(), nullable=False),
        sa.Column("evidence_gaps_json", _json_type(), nullable=False),
        sa.Column("facts_json", _json_type(), nullable=False),
        sa.Column("claims_json", _json_type(), nullable=False),
        sa.Column("assumptions_json", _json_type(), nullable=False),
        sa.Column("risks_json", _json_type(), nullable=False),
        sa.Column("alternative_actions_json", _json_type(), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_REVISION')",
            name="valid_rec_status",
        ),
        sa.CheckConstraint(
            "advisory_only IS TRUE",
            name="rec_advisory_only_required",
        ),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="valid_rec_confidence",
        ),
        sa.CheckConstraint(
            "invalid_citations_rejected >= 0",
            name="valid_rec_invalid_citations",
        ),
        sa.CheckConstraint(
            "retrieval_mode IN ('KEYWORD_ONLY_PGVECTOR_UNAVAILABLE', 'HYBRID_PGVECTOR')",
            name="valid_rec_retrieval_mode",
        ),
        sa.CheckConstraint(
            "(status IN ('APPROVED', 'REJECTED', 'NEEDS_REVISION') AND reviewed_by_user_id IS NOT NULL AND reviewed_at IS NOT NULL) "
            "OR (status IN ('DRAFT', 'PENDING_REVIEW'))",
            name="rec_review_fields_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_res_rec_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.user_id"],
            name="fk_res_rec_requested_by_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"],
            ["users.user_id"],
            name="fk_res_rec_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("recommendation_id", name="pk_resolution_recommendations"),
    )
    op.create_index(
        "ix_resolution_recommendations_grievance_id",
        "resolution_recommendations",
        ["grievance_id"],
    )
    op.create_index(
        "ix_res_rec_grievance_created",
        "resolution_recommendations",
        ["grievance_id", "created_at"],
    )
    op.create_index(
        "ix_res_rec_status",
        "resolution_recommendations",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_res_rec_status", table_name="resolution_recommendations")
    op.drop_index("ix_res_rec_grievance_created", table_name="resolution_recommendations")
    op.drop_index(
        "ix_resolution_recommendations_grievance_id",
        table_name="resolution_recommendations",
    )
    op.drop_table("resolution_recommendations")
