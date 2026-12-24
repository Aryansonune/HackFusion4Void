"""Create Phase 4.12 workflow_runs, workflow_checkpoints, and workflow_stage_events tables.

Revision ID: 0015_phase412_workflows
Revises: 0014_phase411_communications
Create Date: 2026-12-25 02:45:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0015_phase412_workflows"
down_revision: Union[str, Sequence[str], None] = "0014_phase411_communications"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("initiated_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "workflow_status",
            sa.String(length=32),
            nullable=False,
            server_default="RUNNING",
        ),
        sa.Column(
            "current_stage",
            sa.String(length=40),
            nullable=False,
            server_default="INITIALIZE",
        ),
        sa.Column("pending_human_approval", sa.String(length=40), nullable=True),
        sa.Column("completed_stages_json", _json_type(), nullable=False),
        sa.Column("failed_stage", sa.String(length=40), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("safe_error_message", sa.String(length=500), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("recommendation_id", sa.String(length=36), nullable=True),
        sa.Column("communication_id", sa.String(length=36), nullable=True),
        sa.Column("state_snapshot_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["initiated_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "workflow_status IN ('RUNNING', 'WAITING_FOR_REVIEW', 'COMPLETED', "
            "'COMPLETED_WITH_WARNINGS', 'FAILED', 'CANCELLED')",
            name="ck_workflow_runs_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_workflow_runs_retry_nonneg"),
        sa.PrimaryKeyConstraint("workflow_run_id"),
    )
    op.create_index("ix_workflow_runs_grievance_id", "workflow_runs", ["grievance_id"], unique=False)
    op.create_index(
        "ix_workflow_runs_initiated_by_user_id",
        "workflow_runs",
        ["initiated_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_runs_grievance_status",
        "workflow_runs",
        ["grievance_id", "workflow_status"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_runs_dept_status",
        "workflow_runs",
        ["department_id", "workflow_status"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_runs_grievance_idem",
        "workflow_runs",
        ["grievance_id", "idempotency_key"],
        unique=False,
    )

    op.create_table(
        "workflow_checkpoints",
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=64), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=64), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(length=64), nullable=True),
        sa.Column("checkpoint_type", sa.String(length=64), nullable=True),
        sa.Column("checkpoint_payload", sa.Text(), nullable=False),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("writes_json", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("thread_id", "checkpoint_ns", "checkpoint_id"),
    )
    op.create_index(
        "ix_workflow_checkpoints_thread_ns",
        "workflow_checkpoints",
        ["thread_id", "checkpoint_ns"],
        unique=False,
    )

    op.create_table(
        "workflow_stage_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("stage_name", sa.String(length=40), nullable=False),
        sa.Column("stage_status", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["workflow_runs.workflow_run_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_workflow_stage_events_workflow_run_id",
        "workflow_stage_events",
        ["workflow_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_stage_events_run_started",
        "workflow_stage_events",
        ["workflow_run_id", "started_at"],
        unique=False,
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grs_app_runtime') THEN "
            "REVOKE ALL ON TABLE public.workflow_runs FROM PUBLIC, grs_app_runtime; "
            "REVOKE ALL ON TABLE public.workflow_checkpoints FROM PUBLIC, grs_app_runtime; "
            "REVOKE ALL ON TABLE public.workflow_stage_events FROM PUBLIC, grs_app_runtime; "
            "GRANT SELECT, INSERT, UPDATE ON TABLE public.workflow_runs TO grs_app_runtime; "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.workflow_checkpoints TO grs_app_runtime; "
            "GRANT SELECT, INSERT ON TABLE public.workflow_stage_events TO grs_app_runtime; "
            "END IF; "
            "END $$;"
        )


def downgrade() -> None:
    op.drop_index("ix_workflow_stage_events_run_started", table_name="workflow_stage_events")
    op.drop_index("ix_workflow_stage_events_workflow_run_id", table_name="workflow_stage_events")
    op.drop_table("workflow_stage_events")

    op.drop_index("ix_workflow_checkpoints_thread_ns", table_name="workflow_checkpoints")
    op.drop_table("workflow_checkpoints")

    op.drop_index("ix_workflow_runs_grievance_idem", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_dept_status", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_grievance_status", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_initiated_by_user_id", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_grievance_id", table_name="workflow_runs")
    op.drop_table("workflow_runs")
