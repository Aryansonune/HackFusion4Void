"""Extension 3: department task dependencies, deadlines and hand-off history.

Revision ID: 0020_ext3_task_dependencies
Revises: 0019_phase418_refresh_tokens
Create Date: 2026-12-30 10:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0020_ext3_task_dependencies"
down_revision: Union[str, Sequence[str], None] = "0019_phase418_refresh_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("officer_level", sa.String(length=16), nullable=True))
        batch.create_check_constraint(
            "valid_officer_level",
            "officer_level IS NULL OR officer_level IN ('duty', 'supervisor', 'senior')",
        )
        batch.create_check_constraint(
            "officer_level_officer_only",
            "(role = 'OFFICER') OR (officer_level IS NULL)",
        )
    with op.batch_alter_table("cross_department_tasks") as batch:
        batch.add_column(sa.Column("title", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("current_department_id", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column(
                "is_required",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
        batch.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column("overdue_escalated_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.create_foreign_key(
            "fk_cross_dept_tasks_current_department",
            "department_directory",
            ["current_department_id"],
            ["department_id"],
            ondelete="RESTRICT",
        )
        batch.create_index(
            "ix_cross_department_tasks_current_department_id",
            ["current_department_id"],
        )

    # Backfill tasks created before this extension: owner = secondary department,
    # deadline = the grievance SLA deadline, resolved_at = last update for done tasks.
    op.execute(
        "UPDATE cross_department_tasks SET current_department_id = secondary_department_id "
        "WHERE current_department_id IS NULL"
    )
    op.execute(
        "UPDATE cross_department_tasks SET due_at = ("
        "SELECT g.sla_due_at FROM grievances g "
        "WHERE g.grievance_id = cross_department_tasks.grievance_id) "
        "WHERE due_at IS NULL"
    )
    op.execute(
        "UPDATE cross_department_tasks SET resolved_at = updated_at "
        "WHERE status = 'RESOLVED' AND resolved_at IS NULL"
    )

    op.create_table(
        "task_dependencies",
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("depends_on_task_id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("task_id <> depends_on_task_id", name="task_dependency_not_self"),
        sa.ForeignKeyConstraint(
            ["task_id"], ["cross_department_tasks.subtask_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["depends_on_task_id"], ["cross_department_tasks.subtask_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("task_id", "depends_on_task_id"),
    )
    op.create_index(
        "ix_task_dependencies_depends_on_task_id",
        "task_dependencies",
        ["depends_on_task_id"],
    )

    op.create_table(
        "task_transfers",
        sa.Column("transfer_id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("from_department_id", sa.String(length=32), nullable=False),
        sa.Column("to_department_id", sa.String(length=32), nullable=False),
        sa.Column("transferred_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("outcome_detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('APPLIED', 'BLOCKED_LOOP', 'BLOCKED_LIMIT')",
            name="valid_task_transfer_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["cross_department_tasks.subtask_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["from_department_id"], ["department_directory.department_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["to_department_id"], ["department_directory.department_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["transferred_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("transfer_id"),
    )
    op.create_index("ix_task_transfers_task_id", "task_transfers", ["task_id"])
    op.create_index("ix_task_transfers_grievance_id", "task_transfers", ["grievance_id"])
    op.create_index("ix_task_transfers_created_at", "task_transfers", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_task_transfers_created_at", table_name="task_transfers")
    op.drop_index("ix_task_transfers_grievance_id", table_name="task_transfers")
    op.drop_index("ix_task_transfers_task_id", table_name="task_transfers")
    op.drop_table("task_transfers")
    op.drop_index("ix_task_dependencies_depends_on_task_id", table_name="task_dependencies")
    op.drop_table("task_dependencies")
    with op.batch_alter_table("cross_department_tasks") as batch:
        batch.drop_index("ix_cross_department_tasks_current_department_id")
        batch.drop_constraint("fk_cross_dept_tasks_current_department", type_="foreignkey")
        batch.drop_column("overdue_escalated_at")
        batch.drop_column("resolved_at")
        batch.drop_column("is_required")
        batch.drop_column("due_at")
        batch.drop_column("current_department_id")
        batch.drop_column("title")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("officer_level_officer_only", type_="check")
        batch.drop_constraint("valid_officer_level", type_="check")
        batch.drop_column("officer_level")
