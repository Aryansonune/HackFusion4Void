"""Create Phase 2 synthetic dataset tables.

Revision ID: 0001_phase2_dataset_tables
Revises:
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0001_phase2_dataset_tables"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "department_directory",
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("department_name", sa.String(length=255), nullable=False),
        sa.Column("service_scope", sa.Text(), nullable=False),
        sa.Column("jurisdiction_type", sa.String(length=64), nullable=False),
        sa.Column("jurisdiction_mapping", sa.Text(), nullable=False),
        sa.Column("contact_email_demo", sa.String(length=255), nullable=False),
        sa.Column("contact_channel", sa.String(length=128), nullable=False),
        sa.Column("mock_webhook_id", sa.String(length=64), nullable=False),
        sa.Column("is_real_contact", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("department_id", name="pk_department_directory"),
    )

    op.create_table(
        "grievance_category_master",
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False),
        sa.Column("subcategory", sa.String(length=255), nullable=False),
        sa.Column("responsible_department_id", sa.String(length=32), nullable=False),
        sa.Column("responsible_department", sa.String(length=255), nullable=False),
        sa.Column("default_assignee", sa.String(length=255), nullable=False),
        sa.Column("sla_days", sa.Integer(), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("identity_hiding", sa.Boolean(), nullable=False),
        sa.Column("default_priority", sa.String(length=32), nullable=False),
        sa.Column("auto_resolution_allowed", sa.Boolean(), nullable=False),
        sa.Column("policy_note", sa.Text(), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sla_days > 0",
            name="sla_days_positive",
        ),
        sa.ForeignKeyConstraint(
            ["responsible_department_id"],
            ["department_directory.department_id"],
            name="fk_category_master_resp_dept",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("category_id", name="pk_grievance_category_master"),
    )
    op.create_index(
        "ix_grievance_category_master_responsible_department_id",
        "grievance_category_master",
        ["responsible_department_id"],
        unique=False,
    )

    op.create_table(
        "mock_grievance_history",
        sa.Column("grievance_id", sa.String(length=32), nullable=False),
        sa.Column("complaint_text", sa.Text(), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False),
        sa.Column("subcategory", sa.String(length=255), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("broad_location_taluka", sa.String(length=128), nullable=False),
        sa.Column("broad_location_locality", sa.String(length=128), nullable=False),
        sa.Column("submission_date", sa.Date(), nullable=False),
        sa.Column("resolution_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("resolution_text", sa.Text(), nullable=True),
        sa.Column("citizen_feedback", sa.String(length=128), nullable=False),
        sa.Column("priority", sa.String(length=32), nullable=False),
        sa.Column("sla_days", sa.Integer(), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("identity_hiding", sa.Boolean(), nullable=False),
        sa.Column("resolution_actor", sa.String(length=64), nullable=False),
        sa.Column("ai_auto_closed", sa.Boolean(), nullable=False),
        sa.Column("data_origin", sa.String(length=64), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sla_days > 0",
            name="sla_days_positive",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["grievance_category_master.category_id"],
            name="fk_history_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_history_department",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("grievance_id", name="pk_mock_grievance_history"),
    )
    op.create_index(
        "ix_mock_grievance_history_broad_location_taluka",
        "mock_grievance_history",
        ["broad_location_taluka"],
        unique=False,
    )
    op.create_index(
        "ix_mock_grievance_history_category_id",
        "mock_grievance_history",
        ["category_id"],
        unique=False,
    )
    op.create_index(
        "ix_mock_grievance_history_department_id",
        "mock_grievance_history",
        ["department_id"],
        unique=False,
    )
    op.create_index(
        "ix_mock_grievance_history_sensitive",
        "mock_grievance_history",
        ["sensitive"],
        unique=False,
    )
    op.create_index(
        "ix_mock_grievance_history_status",
        "mock_grievance_history",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_mock_grievance_history_submission_date",
        "mock_grievance_history",
        ["submission_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_mock_grievance_history_submission_date", table_name="mock_grievance_history")
    op.drop_index("ix_mock_grievance_history_status", table_name="mock_grievance_history")
    op.drop_index("ix_mock_grievance_history_sensitive", table_name="mock_grievance_history")
    op.drop_index("ix_mock_grievance_history_department_id", table_name="mock_grievance_history")
    op.drop_index("ix_mock_grievance_history_category_id", table_name="mock_grievance_history")
    op.drop_index("ix_mock_grievance_history_broad_location_taluka", table_name="mock_grievance_history")
    op.drop_table("mock_grievance_history")

    op.drop_index(
        "ix_grievance_category_master_responsible_department_id",
        table_name="grievance_category_master",
    )
    op.drop_table("grievance_category_master")

    op.drop_table("department_directory")
