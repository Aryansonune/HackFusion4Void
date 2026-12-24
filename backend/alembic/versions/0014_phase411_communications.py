"""Create Phase 4.11 citizen_communications table for officer-reviewed citizen updates.

Revision ID: 0014_phase411_communications
Revises: 0013_phase49_recommendations
Create Date: 2026-12-25 02:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0014_phase411_communications"
down_revision: Union[str, Sequence[str], None] = "0013_phase49_recommendations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "citizen_communications",
        sa.Column("communication_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("communication_type", sa.String(length=32), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("draft_content", sa.Text(), nullable=False),
        sa.Column("final_content", sa.Text(), nullable=True),
        sa.Column("source_context_json", _json_type(), nullable=False),
        sa.Column("verified_facts_json", _json_type(), nullable=False),
        sa.Column("ai_provider", sa.String(length=32), nullable=True),
        sa.Column("ai_model_name", sa.String(length=64), nullable=True),
        sa.Column("prompt_id", sa.String(length=64), nullable=True),
        sa.Column("prompt_version", sa.String(length=16), nullable=True),
        sa.Column("fallback_used", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("delivery_status", sa.String(length=32), nullable=False),
        sa.Column("delivery_provider", sa.String(length=32), nullable=True),
        sa.Column("delivery_reference_id", sa.String(length=64), nullable=True),
        sa.Column("delivery_error_sanitized", sa.String(length=255), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "communication_type IN ('STATUS_UPDATE', 'CLARIFICATION_REQUEST', 'RESOLUTION_NOTICE', 'ESCALATION_NOTICE')",
            name="valid_comm_type",
        ),
        sa.CheckConstraint(
            "language IN ('en', 'hi', 'mr')",
            name="valid_comm_language",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'NEEDS_REVISION', 'QUEUED', 'SENT', 'FAILED')",
            name="valid_comm_status",
        ),
        sa.CheckConstraint(
            "delivery_status IN ('NOT_SENT', 'QUEUED', 'MOCK_DELIVERED', 'DELIVERED', 'FAILED')",
            name="valid_comm_delivery_status",
        ),
        sa.CheckConstraint(
            "(status IN ('APPROVED', 'QUEUED', 'SENT', 'FAILED') AND final_content IS NOT NULL AND reviewed_by_user_id IS NOT NULL AND approved_at IS NOT NULL) "
            "OR (status IN ('REJECTED', 'NEEDS_REVISION') AND reviewed_by_user_id IS NOT NULL) "
            "OR (status IN ('DRAFT', 'PENDING_REVIEW'))",
            name="comm_review_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_comm_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_comm_created_by_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"],
            ["users.user_id"],
            name="fk_comm_reviewed_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("communication_id", name="pk_citizen_communications"),
    )
    op.create_index(
        "ix_citizen_communications_grievance_id",
        "citizen_communications",
        ["grievance_id"],
    )
    op.create_index(
        "ix_citizen_comm_grievance_created",
        "citizen_communications",
        ["grievance_id", "created_at"],
    )
    op.create_index(
        "ix_citizen_comm_status",
        "citizen_communications",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_citizen_comm_status", table_name="citizen_communications")
    op.drop_index("ix_citizen_comm_grievance_created", table_name="citizen_communications")
    op.drop_index(
        "ix_citizen_communications_grievance_id",
        table_name="citizen_communications",
    )
    op.drop_table("citizen_communications")
