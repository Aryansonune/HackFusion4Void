"""Create Phase 4.13 automation_tasks, automation_action_proposals, and automation_execution_events.

Revision ID: 0016_phase413_automation
Revises: 0015_phase412_workflows
Create Date: 2026-12-25 03:35:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0016_phase413_automation"
down_revision: Union[str, Sequence[str], None] = "0015_phase412_workflows"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "automation_tasks",
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("assigned_officer_user_id", sa.String(length=36), nullable=True),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("explanation", sa.String(length=500), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_officer_user_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('OPEN', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
            name="ck_automation_tasks_status",
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_automation_tasks_priority",
        ),
        sa.PrimaryKeyConstraint("task_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_automation_tasks_idem"),
    )
    op.create_index("ix_automation_tasks_grievance_id", "automation_tasks", ["grievance_id"])
    op.create_index(
        "ix_automation_tasks_grievance_status",
        "automation_tasks",
        ["grievance_id", "status"],
    )
    op.create_index(
        "ix_automation_tasks_dept_status",
        "automation_tasks",
        ["department_id", "status"],
    )

    op.create_table(
        "automation_action_proposals",
        sa.Column("proposal_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("context_json", _json_type(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PROPOSED"),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("proposed_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("review_comment", sa.String(length=500), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_outcome", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["proposed_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["executed_by_user_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('PROPOSED', 'APPROVED', 'REJECTED', 'EXECUTED', 'FAILED')",
            name="ck_automation_proposals_status",
        ),
        sa.PrimaryKeyConstraint("proposal_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_automation_proposals_idem"),
    )
    op.create_index(
        "ix_automation_action_proposals_grievance_id",
        "automation_action_proposals",
        ["grievance_id"],
    )
    op.create_index(
        "ix_automation_proposals_grievance_status",
        "automation_action_proposals",
        ["grievance_id", "status"],
    )
    op.create_index(
        "ix_automation_proposals_dept_status",
        "automation_action_proposals",
        ["department_id", "status"],
    )

    op.create_table(
        "automation_execution_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=True),
        sa.Column("rule_version", sa.String(length=16), nullable=True),
        sa.Column("proposal_id", sa.String(length=36), nullable=True),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_automation_execution_events_grievance_id",
        "automation_execution_events",
        ["grievance_id"],
    )
    op.create_index(
        "ix_automation_events_grievance_created",
        "automation_execution_events",
        ["grievance_id", "created_at"],
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grs_app_runtime') THEN "
            "REVOKE ALL ON TABLE public.automation_tasks FROM PUBLIC, grs_app_runtime; "
            "REVOKE ALL ON TABLE public.automation_action_proposals FROM PUBLIC, grs_app_runtime; "
            "REVOKE ALL ON TABLE public.automation_execution_events FROM PUBLIC, grs_app_runtime; "
            "GRANT SELECT, INSERT, UPDATE ON TABLE public.automation_tasks TO grs_app_runtime; "
            "GRANT SELECT, INSERT, UPDATE ON TABLE public.automation_action_proposals TO grs_app_runtime; "
            "GRANT SELECT, INSERT ON TABLE public.automation_execution_events TO grs_app_runtime; "
            "END IF; "
            "END $$;"
        )


def downgrade() -> None:
    op.drop_index("ix_automation_events_grievance_created", table_name="automation_execution_events")
    op.drop_index("ix_automation_execution_events_grievance_id", table_name="automation_execution_events")
    op.drop_table("automation_execution_events")

    op.drop_index("ix_automation_proposals_dept_status", table_name="automation_action_proposals")
    op.drop_index("ix_automation_proposals_grievance_status", table_name="automation_action_proposals")
    op.drop_index(
        "ix_automation_action_proposals_grievance_id",
        table_name="automation_action_proposals",
    )
    op.drop_table("automation_action_proposals")

    op.drop_index("ix_automation_tasks_dept_status", table_name="automation_tasks")
    op.drop_index("ix_automation_tasks_grievance_status", table_name="automation_tasks")
    op.drop_index("ix_automation_tasks_grievance_id", table_name="automation_tasks")
    op.drop_table("automation_tasks")
