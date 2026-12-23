"""Create Phase 4.6 sla_escalations table for idempotent mock SLA escalation dispatch.

Revision ID: 0010_phase46_sla_escalations
Revises: 0009_phase45_duplicate_detection
Create Date: 2026-12-23 22:02:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_phase46_sla_escalations"
down_revision: Union[str, Sequence[str], None] = "0009_phase45_duplicate_detection"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sla_escalations",
        sa.Column("escalation_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("action_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("risk_level", sa.String(length=32), nullable=False),
        sa.Column("mock_webhook_id", sa.String(length=64), nullable=False),
        sa.Column(
            "is_mock_dispatch",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("dispatch_outcome", sa.String(length=32), nullable=False),
        sa.Column("triggered_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action_type IN ('SLA_ESCALATION')",
            name="valid_sla_esc_action_type",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'RESOLVED')",
            name="valid_sla_esc_status",
        ),
        sa.CheckConstraint(
            "risk_level IN ('NORMAL', 'AT_RISK', 'HIGH_BREACH_RISK', 'BREACHED')",
            name="valid_sla_esc_risk_level",
        ),
        sa.CheckConstraint(
            "is_mock_dispatch IS TRUE",
            name="sla_esc_mock_only",
        ),
        sa.CheckConstraint(
            "dispatch_outcome IN ('MOCK_DISPATCHED')",
            name="valid_sla_esc_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_sla_esc_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_sla_esc_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["triggered_by_user_id"],
            ["users.user_id"],
            name="fk_sla_esc_triggered_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("escalation_id", name="pk_sla_escalations"),
    )
    op.create_index("ix_sla_escalations_grievance_id", "sla_escalations", ["grievance_id"])
    op.create_index("ix_sla_escalations_department_id", "sla_escalations", ["department_id"])
    op.create_index(
        "ix_sla_escalations_dept_status",
        "sla_escalations",
        ["department_id", "status"],
    )
    op.create_index(
        "uq_sla_escalations_one_active",
        "sla_escalations",
        ["grievance_id", "action_type"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("uq_sla_escalations_one_active", table_name="sla_escalations")
    op.drop_index("ix_sla_escalations_dept_status", table_name="sla_escalations")
    op.drop_index("ix_sla_escalations_department_id", table_name="sla_escalations")
    op.drop_index("ix_sla_escalations_grievance_id", table_name="sla_escalations")
    op.drop_table("sla_escalations")
