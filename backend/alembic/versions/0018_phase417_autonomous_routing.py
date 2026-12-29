"""Add Phase 4.17 autonomous routing, officer routing profiles, exceptions, notifications, and cross-dept tasks.

Revision ID: 0018_phase417_autonomous_routing
Revises: 0017_phase416_officer
Create Date: 2026-12-29 07:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0018_phase417_autonomous_routing"
down_revision: Union[str, Sequence[str], None] = "0017_phase416_officer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "officer_routing_profiles",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False),
        sa.Column("jurisdiction_area", sa.String(length=128), nullable=True),
        sa.Column("skills_json", _json_type(), nullable=False),
        sa.Column("is_designated_duty_officer", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "assignment_decisions",
        sa.Column("decision_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("model_or_provider", sa.String(length=128), nullable=False),
        sa.Column("classification_confidence", sa.Float(), nullable=False),
        sa.Column("original_category_id", sa.String(length=32), nullable=False),
        sa.Column("recommended_category_id", sa.String(length=32), nullable=False),
        sa.Column("final_department_id", sa.String(length=32), nullable=False),
        sa.Column("secondary_department_id", sa.String(length=32), nullable=True),
        sa.Column("policy_decision", sa.String(length=64), nullable=False),
        sa.Column("selected_officer_user_id", sa.String(length=36), nullable=True),
        sa.Column("selected_score", sa.Float(), nullable=True),
        sa.Column("eligible_candidates_json", _json_type(), nullable=False),
        sa.Column("ineligible_candidates_json", _json_type(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("execution_result", sa.String(length=32), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("pipeline_trace_json", _json_type(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["selected_officer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("decision_id"),
    )
    op.create_index("ix_assignment_decisions_grievance_id", "assignment_decisions", ["grievance_id"])
    op.create_index(
        "ix_assignment_decisions_selected_officer_user_id",
        "assignment_decisions",
        ["selected_officer_user_id"],
    )
    op.create_index("ix_assignment_decisions_created_at", "assignment_decisions", ["created_at"])

    op.create_table(
        "assignment_exceptions",
        sa.Column("exception_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("reason_detail", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('OPEN', 'RESOLVED', 'DISMISSED')",
            name="valid_assignment_exception_status",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department_directory.department_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("exception_id"),
    )
    op.create_index("ix_assignment_exceptions_grievance_id", "assignment_exceptions", ["grievance_id"])
    op.create_index("ix_assignment_exceptions_department_id", "assignment_exceptions", ["department_id"])
    op.create_index("ix_assignment_exceptions_status", "assignment_exceptions", ["status"])

    op.create_table(
        "system_notifications",
        sa.Column("notification_id", sa.String(length=36), nullable=False),
        sa.Column("recipient_user_id", sa.String(length=36), nullable=True),
        sa.Column("recipient_role", sa.String(length=32), nullable=True),
        sa.Column("grievance_id", sa.String(length=36), nullable=True),
        sa.Column("notification_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metadata_json", _json_type(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("notification_id"),
    )
    op.create_index("ix_system_notifications_recipient_user_id", "system_notifications", ["recipient_user_id"])
    op.create_index("ix_system_notifications_recipient_role", "system_notifications", ["recipient_role"])
    op.create_index("ix_system_notifications_grievance_id", "system_notifications", ["grievance_id"])
    op.create_index("ix_system_notifications_created_at", "system_notifications", ["created_at"])

    op.create_table(
        "cross_department_tasks",
        sa.Column("subtask_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("primary_department_id", sa.String(length=32), nullable=False),
        sa.Column("secondary_department_id", sa.String(length=32), nullable=False),
        sa.Column("secondary_category_id", sa.String(length=32), nullable=True),
        sa.Column("issue_summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("assigned_officer_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_by_actor", sa.String(length=32), nullable=False),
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
            "status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED')",
            name="valid_cross_dept_task_status",
        ),
        sa.ForeignKeyConstraint(["assigned_officer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["primary_department_id"], ["department_directory.department_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["secondary_department_id"], ["department_directory.department_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("subtask_id"),
    )
    op.create_index("ix_cross_department_tasks_grievance_id", "cross_department_tasks", ["grievance_id"])
    op.create_index(
        "ix_cross_department_tasks_secondary_department_id",
        "cross_department_tasks",
        ["secondary_department_id"],
    )

    op.create_table(
        "autonomous_routing_config",
        sa.Column("config_key", sa.String(length=32), nullable=False),
        sa.Column("auto_assignment_enabled", sa.Boolean(), nullable=False),
        sa.Column("weight_workload", sa.Float(), nullable=False),
        sa.Column("weight_priority_load", sa.Float(), nullable=False),
        sa.Column("weight_sla_risk", sa.Float(), nullable=False),
        sa.Column("weight_expertise", sa.Float(), nullable=False),
        sa.Column("weight_jurisdiction", sa.Float(), nullable=False),
        sa.Column("designation_bonus", sa.Float(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("config_key"),
    )


def downgrade() -> None:
    op.drop_table("autonomous_routing_config")
    op.drop_index("ix_cross_department_tasks_secondary_department_id", table_name="cross_department_tasks")
    op.drop_index("ix_cross_department_tasks_grievance_id", table_name="cross_department_tasks")
    op.drop_table("cross_department_tasks")
    op.drop_index("ix_system_notifications_created_at", table_name="system_notifications")
    op.drop_index("ix_system_notifications_grievance_id", table_name="system_notifications")
    op.drop_index("ix_system_notifications_recipient_role", table_name="system_notifications")
    op.drop_index("ix_system_notifications_recipient_user_id", table_name="system_notifications")
    op.drop_table("system_notifications")
    op.drop_index("ix_assignment_exceptions_status", table_name="assignment_exceptions")
    op.drop_index("ix_assignment_exceptions_department_id", table_name="assignment_exceptions")
    op.drop_index("ix_assignment_exceptions_grievance_id", table_name="assignment_exceptions")
    op.drop_table("assignment_exceptions")
    op.drop_index("ix_assignment_decisions_created_at", table_name="assignment_decisions")
    op.drop_index("ix_assignment_decisions_selected_officer_user_id", table_name="assignment_decisions")
    op.drop_index("ix_assignment_decisions_grievance_id", table_name="assignment_decisions")
    op.drop_table("assignment_decisions")
    op.drop_table("officer_routing_profiles")
