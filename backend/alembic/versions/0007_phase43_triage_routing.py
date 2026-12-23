"""Create Phase 4.3 grievance_triage_recommendations table.

Revision ID: 0007_phase43_triage_routing
Revises: 0006_phase4_intake_drafts
Create Date: 2026-12-22 22:30:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_phase43_triage_routing"
down_revision: Union[str, Sequence[str], None] = "0006_phase4_intake_drafts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

    op.create_table(
        "grievance_triage_recommendations",
        sa.Column("triage_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("requested_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("ai_category_id", sa.String(length=32), nullable=True),
        sa.Column("ai_department_id", sa.String(length=32), nullable=True),
        sa.Column("ai_priority", sa.String(length=8), nullable=False),
        sa.Column("ai_confidence", sa.Float(), nullable=False),
        sa.Column("ai_model_name", sa.String(length=64), nullable=True),
        sa.Column("ai_provider", sa.String(length=32), nullable=True),
        sa.Column("effective_category_id", sa.String(length=32), nullable=False),
        sa.Column("effective_department_id", sa.String(length=32), nullable=False),
        sa.Column("effective_priority", sa.String(length=8), nullable=False),
        sa.Column("reasoning_summary", sa.Text(), nullable=False),
        sa.Column("evidence_json", json_type, nullable=False),
        sa.Column("requires_human_review", sa.Boolean(), nullable=False),
        sa.Column("review_reasons_json", json_type, nullable=False),
        sa.Column("recommended_next_step", sa.Text(), nullable=False),
        sa.Column("policy_guardrail_applied", sa.Boolean(), nullable=False),
        sa.Column("fallback_used", sa.Boolean(), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "ai_priority IN ('P1', 'P2', 'P3')",
            name="valid_triage_ai_priority",
        ),
        sa.CheckConstraint(
            "effective_priority IN ('P1', 'P2', 'P3')",
            name="valid_triage_effective_priority",
        ),
        sa.CheckConstraint(
            "ai_confidence >= 0.0 AND ai_confidence <= 1.0",
            name="valid_triage_ai_confidence",
        ),
        sa.CheckConstraint(
            "review_status IN ('PENDING_REVIEW', 'ACCEPTED', 'MODIFIED', 'REJECTED')",
            name="valid_triage_review_status",
        ),
        sa.CheckConstraint(
            "NOT (fallback_used IS TRUE AND requires_human_review IS FALSE)",
            name="triage_fallback_requires_review",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_triage_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.user_id"],
            name="fk_triage_requested_by_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["effective_category_id"],
            ["grievance_category_master.category_id"],
            name="fk_triage_effective_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["effective_department_id"],
            ["department_directory.department_id"],
            name="fk_triage_effective_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"],
            ["users.user_id"],
            name="fk_triage_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("triage_id", name="pk_grievance_triage_recommendations"),
    )
    op.create_index(
        "ix_grievance_triage_recommendations_grievance_id",
        "grievance_triage_recommendations",
        ["grievance_id"],
        unique=False,
    )
    op.create_index(
        "ix_grievance_triage_grievance_created",
        "grievance_triage_recommendations",
        ["grievance_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_grievance_triage_grievance_created",
        table_name="grievance_triage_recommendations",
    )
    op.drop_index(
        "ix_grievance_triage_recommendations_grievance_id",
        table_name="grievance_triage_recommendations",
    )
    op.drop_table("grievance_triage_recommendations")
