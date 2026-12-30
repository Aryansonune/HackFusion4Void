"""Add grievance_policy_states and grievance_policy_reconciliations for live activation.

Revision ID: 0022_ext1_grievance_policy_state
Revises: 0021_ext1_policy_immutability
Create Date: 2026-12-30 01:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0022_ext1_grievance_policy_state"
down_revision: Union[str, Sequence[str], None] = "0021_ext1_policy_immutability"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "grievance_policy_states",
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("effective_policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("effective_policy_version_code", sa.String(length=32), nullable=False),
        sa.Column("effective_department_id", sa.String(length=32), nullable=False),
        sa.Column("effective_sla_days", sa.Integer(), nullable=False),
        sa.Column("effective_sla_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_requires_human_review", sa.Boolean(), nullable=False),
        sa.Column("effective_evidence_mode", sa.String(length=32), nullable=True),
        sa.Column("effective_escalation_hours", sa.String(length=32), nullable=True),
        sa.Column("missing_required_fields_json", sa.JSON(), nullable=False),
        sa.Column("answers_json", sa.JSON(), nullable=False),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("effective_sla_days > 0", name="ck_grievance_policy_states_sla_positive"),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_grievance_policy_states_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["effective_policy_version_id"],
            ["policy_versions.version_id"],
            name="fk_grievance_policy_states_version",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("grievance_id"),
    )
    op.create_index(
        "ix_grievance_policy_states_effective_policy_version_id",
        "grievance_policy_states",
        ["effective_policy_version_id"],
        unique=False,
    )

    op.create_table(
        "grievance_policy_reconciliations",
        sa.Column("reconciliation_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("policy_version_before", sa.String(length=32), nullable=False),
        sa.Column("policy_version_after", sa.String(length=32), nullable=False),
        sa.Column("previous_department_id", sa.String(length=32), nullable=False),
        sa.Column("new_department_id", sa.String(length=32), nullable=False),
        sa.Column("previous_sla_days", sa.Integer(), nullable=False),
        sa.Column("new_sla_days", sa.Integer(), nullable=False),
        sa.Column("previous_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("new_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("missing_fields_json", sa.JSON(), nullable=False),
        sa.Column("reconciliation_reason", sa.String(length=255), nullable=False),
        sa.Column("activation_request_id", sa.String(length=128), nullable=True),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_grievance_policy_reconciliations_grievance",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("reconciliation_id"),
    )
    op.create_index(
        "ix_grievance_policy_reconciliations_grievance_id",
        "grievance_policy_reconciliations",
        ["grievance_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_grievance_policy_reconciliations_grievance_id",
        table_name="grievance_policy_reconciliations",
    )
    op.drop_table("grievance_policy_reconciliations")
    op.drop_index(
        "ix_grievance_policy_states_effective_policy_version_id",
        table_name="grievance_policy_states",
    )
    op.drop_table("grievance_policy_states")
