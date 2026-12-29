"""Add silent citizen follow-up state and idempotent reminder event tables.

Revision ID: 0020_silent_citizen_followups
Revises: 0019_phase418_refresh_tokens
Create Date: 2026-12-30 00:52:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0020_silent_citizen_followups"
down_revision: Union[str, Sequence[str], None] = "0019_phase418_refresh_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON_VARIANT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "citizen_followup_states",
        sa.Column("followup_id", sa.String(length=36), nullable=False),
        sa.Column("target_key", sa.String(length=128), nullable=False),
        sa.Column("citizen_user_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=True),
        sa.Column("draft_id", sa.String(length=36), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="AWAITING_REPLY"),
        sa.Column("awaiting_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reminder_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("flagged_for_human", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("flagged_reason", sa.Text(), nullable=True),
        sa.Column("closure_blocked_no_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("acknowledged_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('DRAFT_INCOMPLETE', 'CLARIFICATION', 'RESOLUTION_CONFIRMATION')",
            name="valid_followup_kind",
        ),
        sa.CheckConstraint(
            "status IN ('AWAITING_REPLY', 'FLAGGED_FOR_HUMAN', 'HUMAN_ACKNOWLEDGED', 'CLOSED_BY_EXPLICIT_ACTION')",
            name="valid_followup_status",
        ),
        sa.CheckConstraint("reminder_count >= 0", name="followup_reminder_count_non_negative"),
        sa.CheckConstraint(
            "(grievance_id IS NOT NULL) OR (draft_id IS NOT NULL)",
            name="followup_requires_target",
        ),
        sa.ForeignKeyConstraint(["citizen_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["draft_id"], ["intake_drafts.draft_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["acknowledged_by_user_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("followup_id"),
        sa.UniqueConstraint("target_key", name="uq_citizen_followup_target_key"),
    )
    op.create_index("ix_citizen_followup_states_grievance_id", "citizen_followup_states", ["grievance_id"], unique=False)
    op.create_index("ix_citizen_followup_states_draft_id", "citizen_followup_states", ["draft_id"], unique=False)
    op.create_index("ix_followup_status_flagged", "citizen_followup_states", ["status", "flagged_for_human"], unique=False)
    op.create_index("ix_followup_citizen_user", "citizen_followup_states", ["citizen_user_id"], unique=False)

    op.create_table(
        "citizen_followup_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("followup_id", sa.String(length=36), nullable=False),
        sa.Column("event_key", sa.String(length=160), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metadata_json", _JSON_VARIANT, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["followup_id"], ["citizen_followup_states.followup_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint("event_key", name="uq_citizen_followup_event_key"),
    )
    op.create_index(
        "ix_followup_events_followup_created",
        "citizen_followup_events",
        ["followup_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_followup_events_followup_created", table_name="citizen_followup_events")
    op.drop_table("citizen_followup_events")
    op.drop_index("ix_followup_citizen_user", table_name="citizen_followup_states")
    op.drop_index("ix_followup_status_flagged", table_name="citizen_followup_states")
    op.drop_index("ix_citizen_followup_states_draft_id", table_name="citizen_followup_states")
    op.drop_index("ix_citizen_followup_states_grievance_id", table_name="citizen_followup_states")
    op.drop_table("citizen_followup_states")
