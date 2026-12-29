"""Create Phase 4.16 officer_acknowledgments, officer_case_notes, grievance_evidence, and officer_pins.

Revision ID: 0017_phase416_officer
Revises: 0016_phase413_automation
Create Date: 2026-12-28 17:40:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0017_phase416_officer"
down_revision: Union[str, Sequence[str], None] = "0016_phase413_automation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "officer_acknowledgments",
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("officer_user_id", sa.String(length=36), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "acknowledged_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["officer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("grievance_id", name="pk_officer_acknowledgments"),
    )
    op.create_index(
        "ix_officer_acknowledgments_officer_user_id",
        "officer_acknowledgments",
        ["officer_user_id"],
        unique=False,
    )

    op.create_table(
        "officer_case_notes",
        sa.Column("note_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("officer_user_id", sa.String(length=36), nullable=False),
        sa.Column("note_type", sa.String(length=32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "note_type IN ('INTERNAL_NOTE', 'CLARIFICATION_REQUEST', 'DISPUTE_FINDING')",
            name="valid_officer_note_type",
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["officer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("note_id", name="pk_officer_case_notes"),
    )
    op.create_index("ix_officer_case_notes_grievance_id", "officer_case_notes", ["grievance_id"], unique=False)
    op.create_index("ix_officer_case_notes_officer_user_id", "officer_case_notes", ["officer_user_id"], unique=False)
    op.create_index("ix_officer_case_notes_created_at", "officer_case_notes", ["created_at"], unique=False)

    op.create_table(
        "grievance_evidence",
        sa.Column("evidence_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("uploaded_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("size_bytes > 0", name="evidence_size_positive"),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("evidence_id", name="pk_grievance_evidence"),
        sa.UniqueConstraint("storage_key", name="uq_grievance_evidence_storage_key"),
    )
    op.create_index("ix_grievance_evidence_grievance_id", "grievance_evidence", ["grievance_id"], unique=False)
    op.create_index("ix_grievance_evidence_uploaded_by", "grievance_evidence", ["uploaded_by_user_id"], unique=False)

    op.create_table(
        "officer_pins",
        sa.Column("pin_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("officer_user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grievance_id"], ["grievances.grievance_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["officer_user_id"], ["users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("pin_id", name="pk_officer_pins"),
        sa.UniqueConstraint("grievance_id", "officer_user_id", name="uq_officer_pin_pair"),
    )
    op.create_index("ix_officer_pins_grievance_id", "officer_pins", ["grievance_id"], unique=False)
    op.create_index("ix_officer_pins_officer_user_id", "officer_pins", ["officer_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_officer_pins_officer_user_id", table_name="officer_pins")
    op.drop_index("ix_officer_pins_grievance_id", table_name="officer_pins")
    op.drop_table("officer_pins")

    op.drop_index("ix_grievance_evidence_uploaded_by", table_name="grievance_evidence")
    op.drop_index("ix_grievance_evidence_grievance_id", table_name="grievance_evidence")
    op.drop_table("grievance_evidence")

    op.drop_index("ix_officer_case_notes_created_at", table_name="officer_case_notes")
    op.drop_index("ix_officer_case_notes_officer_user_id", table_name="officer_case_notes")
    op.drop_index("ix_officer_case_notes_grievance_id", table_name="officer_case_notes")
    op.drop_table("officer_case_notes")

    op.drop_index("ix_officer_acknowledgments_officer_user_id", table_name="officer_acknowledgments")
    op.drop_table("officer_acknowledgments")
