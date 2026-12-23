"""Create Phase 4.5 duplicate_groups and duplicate_group_members tables.

Revision ID: 0009_phase45_duplicate_detection
Revises: 0008_phase44_knowledge_rag
Create Date: 2026-12-23 21:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0009_phase45_duplicate_detection"
down_revision: Union[str, Sequence[str], None] = "0008_phase44_knowledge_rag"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "duplicate_groups",
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("primary_grievance_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('OPEN', 'CLOSED')", name="valid_dup_group_status"),
        sa.ForeignKeyConstraint(
            ["primary_grievance_id"],
            ["grievances.grievance_id"],
            name="fk_dup_groups_primary_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_dup_groups_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["grievance_category_master.category_id"],
            name="fk_dup_groups_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_dup_groups_created_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("group_id", name="pk_duplicate_groups"),
    )
    op.create_index(
        "ix_duplicate_groups_primary_grievance_id",
        "duplicate_groups",
        ["primary_grievance_id"],
    )
    op.create_index(
        "ix_duplicate_groups_department_id",
        "duplicate_groups",
        ["department_id"],
    )
    op.create_index(
        "ix_dup_groups_dept_status",
        "duplicate_groups",
        ["department_id", "status"],
    )

    op.create_table(
        "duplicate_group_members",
        sa.Column("member_id", sa.String(length=36), nullable=False),
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("member_role", sa.String(length=16), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=True),
        sa.Column(
            "matching_reasons_json",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("linked_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "member_role IN ('PRIMARY', 'DUPLICATE')",
            name="valid_dup_member_role",
        ),
        sa.CheckConstraint(
            "similarity_score IS NULL OR (similarity_score >= 0.0 AND similarity_score <= 1.0)",
            name="valid_dup_member_score",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["duplicate_groups.group_id"],
            name="fk_dup_members_group",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_dup_members_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["linked_by_user_id"],
            ["users.user_id"],
            name="fk_dup_members_linked_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("member_id", name="pk_duplicate_group_members"),
        sa.UniqueConstraint("group_id", "grievance_id", name="uq_dup_member_group_grievance"),
    )
    op.create_index(
        "ix_duplicate_group_members_group_id",
        "duplicate_group_members",
        ["group_id"],
    )
    op.create_index(
        "ix_duplicate_group_members_grievance_id",
        "duplicate_group_members",
        ["grievance_id"],
    )
    op.create_index(
        "ix_dup_members_group_role",
        "duplicate_group_members",
        ["group_id", "member_role"],
    )


def downgrade() -> None:
    op.drop_index("ix_dup_members_group_role", table_name="duplicate_group_members")
    op.drop_index("ix_duplicate_group_members_grievance_id", table_name="duplicate_group_members")
    op.drop_index("ix_duplicate_group_members_group_id", table_name="duplicate_group_members")
    op.drop_table("duplicate_group_members")

    op.drop_index("ix_dup_groups_dept_status", table_name="duplicate_groups")
    op.drop_index("ix_duplicate_groups_department_id", table_name="duplicate_groups")
    op.drop_index("ix_duplicate_groups_primary_grievance_id", table_name="duplicate_groups")
    op.drop_table("duplicate_groups")
