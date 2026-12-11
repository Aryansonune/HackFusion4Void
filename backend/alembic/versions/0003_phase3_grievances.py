"""Create Phase 3 Increment 3 grievances table with immutability triggers.

Revision ID: 0003_phase3_grievances
Revises: 0002_phase3_users_auth
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0003_phase3_grievances"
down_revision: Union[str, Sequence[str], None] = "0002_phase3_users_auth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

IMMUTABLE_GRIEVANCE_COLUMNS: tuple[str, ...] = (
    "grievance_id",
    "citizen_user_id",
    "title",
    "complaint_text",
    "input_language",
    "broad_location_taluka",
    "broad_location_locality",
    "citizen_confirmed",
    "category_id",
    "policy_category",
    "policy_subcategory",
    "policy_department_id",
    "policy_department_name",
    "policy_sla_days",
    "policy_sensitive",
    "policy_identity_hiding",
    "policy_default_priority",
    "policy_auto_resolution_allowed",
    "policy_requires_human_review",
    "policy_auto_close_allowed",
    "policy_routing_mode",
    "policy_note",
    "created_at",
    "sla_due_at",
    "idempotency_key",
    "idempotency_request_hash",
)


def _create_postgresql_triggers() -> None:
    checks = "\n        ".join(
        f"IF NEW.{col} IS DISTINCT FROM OLD.{col} THEN\n"
        f"            RAISE EXCEPTION 'Immutable grievance column % cannot be modified', '{col}';\n"
        f"        END IF;"
        for col in IMMUTABLE_GRIEVANCE_COLUMNS
    )
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION prevent_grievance_immutable_update()
        RETURNS TRIGGER AS $$
        BEGIN
            {checks}
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievances_immutable_update
        BEFORE UPDATE ON grievances
        FOR EACH ROW
        EXECUTE FUNCTION prevent_grievance_immutable_update();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_grievance_delete()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Grievance records cannot be deleted';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievances_prevent_delete
        BEFORE DELETE ON grievances
        FOR EACH ROW
        EXECUTE FUNCTION prevent_grievance_delete();
        """
    )


def _drop_postgresql_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_prevent_delete ON grievances;")
    op.execute("DROP FUNCTION IF EXISTS prevent_grievance_delete();")
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_immutable_update ON grievances;")
    op.execute("DROP FUNCTION IF EXISTS prevent_grievance_immutable_update();")


def _create_sqlite_triggers() -> None:
    conditions = "\n            OR ".join(
        f"OLD.{col} IS NOT NEW.{col}" for col in IMMUTABLE_GRIEVANCE_COLUMNS
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_grievances_immutable_update
        BEFORE UPDATE ON grievances
        FOR EACH ROW
        WHEN (
            {conditions}
        )
        BEGIN
            SELECT RAISE(ABORT, 'Immutable grievance fields cannot be modified');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievances_prevent_delete
        BEFORE DELETE ON grievances
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Grievance records cannot be deleted');
        END;
        """
    )


def _drop_sqlite_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_prevent_delete;")
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_immutable_update;")


def upgrade() -> None:
    op.create_table(
        "grievances",
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("citizen_user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("complaint_text", sa.Text(), nullable=False),
        sa.Column(
            "input_language",
            sa.String(length=16),
            server_default=sa.text("'en'"),
            nullable=False,
        ),
        sa.Column("broad_location_taluka", sa.String(length=128), nullable=False),
        sa.Column("broad_location_locality", sa.String(length=128), nullable=False),
        sa.Column(
            "citizen_confirmed",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("policy_category", sa.String(length=128), nullable=False),
        sa.Column("policy_subcategory", sa.String(length=255), nullable=False),
        sa.Column("policy_department_id", sa.String(length=32), nullable=False),
        sa.Column("policy_department_name", sa.String(length=255), nullable=False),
        sa.Column("policy_sla_days", sa.Integer(), nullable=False),
        sa.Column("policy_sensitive", sa.Boolean(), nullable=False),
        sa.Column("policy_identity_hiding", sa.Boolean(), nullable=False),
        sa.Column("policy_default_priority", sa.String(length=32), nullable=False),
        sa.Column("policy_auto_resolution_allowed", sa.Boolean(), nullable=False),
        sa.Column("policy_requires_human_review", sa.Boolean(), nullable=False),
        sa.Column("policy_auto_close_allowed", sa.Boolean(), nullable=False),
        sa.Column("policy_routing_mode", sa.String(length=32), nullable=False),
        sa.Column("policy_note", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.String(length=32), nullable=False),
        sa.Column("resolution_actor", sa.String(length=32), nullable=True),
        sa.Column(
            "ai_auto_closed",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("resolution_summary", sa.Text(), nullable=True),
        sa.Column(
            "reopened_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("sla_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("idempotency_request_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "citizen_confirmed IS TRUE",
            name="citizen_confirmed_required",
        ),
        sa.CheckConstraint(
            "input_language IN ('en', 'hi', 'mr', 'mixed')",
            name="valid_input_language",
        ),
        sa.CheckConstraint(
            "policy_sla_days > 0",
            name="policy_sla_days_positive",
        ),
        sa.CheckConstraint(
            "reopened_count >= 0",
            name="reopened_count_non_negative",
        ),
        sa.CheckConstraint(
            "length(idempotency_request_hash) = 64",
            name="idempotency_hash_sha256_len",
        ),
        sa.CheckConstraint(
            "sla_due_at > created_at",
            name="sla_due_after_created",
        ),
        sa.CheckConstraint(
            "status IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', "
            "'IN_PROGRESS', 'RESOLVED', 'REJECTED', 'CLOSED', 'DISPUTED', 'REOPENED')",
            name="valid_status",
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="valid_priority",
        ),
        sa.CheckConstraint(
            "policy_routing_mode IN ('HUMAN_REVIEW_REQUIRED', 'STANDARD_ELIGIBLE')",
            name="valid_policy_routing_mode",
        ),
        sa.CheckConstraint(
            "resolution_actor IS NULL OR resolution_actor IN "
            "('HUMAN_OFFICER', 'ADMIN_SUPERVISOR', 'AI_SYSTEM')",
            name="valid_resolution_actor",
        ),
        sa.CheckConstraint(
            "NOT (policy_requires_human_review IS TRUE AND status = 'SUBMITTED')",
            name="human_review_not_submitted",
        ),
        sa.CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND policy_requires_human_review IS FALSE)",
            name="protected_requires_human_review",
        ),
        sa.CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND policy_auto_close_allowed IS TRUE)",
            name="protected_disallows_auto_close",
        ),
        sa.CheckConstraint(
            "(policy_auto_close_allowed IS FALSE) OR "
            "(policy_auto_resolution_allowed IS TRUE "
            "AND policy_sensitive IS FALSE AND policy_identity_hiding IS FALSE)",
            name="auto_close_requires_unprotected_policy",
        ),
        sa.CheckConstraint(
            "(policy_requires_human_review IS TRUE AND policy_routing_mode = 'HUMAN_REVIEW_REQUIRED') "
            "OR (policy_requires_human_review IS FALSE AND policy_routing_mode = 'STANDARD_ELIGIBLE')",
            name="routing_mode_matches_human_review",
        ),
        sa.CheckConstraint(
            "NOT ((policy_sensitive IS TRUE OR policy_identity_hiding IS TRUE) "
            "AND ai_auto_closed IS TRUE)",
            name="protected_never_ai_auto_closed",
        ),
        sa.CheckConstraint(
            "NOT (ai_auto_closed IS TRUE AND policy_auto_close_allowed IS FALSE)",
            name="ai_auto_closed_respects_policy",
        ),
        sa.CheckConstraint(
            "NOT (status IN ('CLOSED', 'REJECTED') AND resolution_actor = 'AI_SYSTEM')",
            name="ai_never_closes_or_rejects",
        ),
        sa.CheckConstraint(
            "NOT (status = 'REJECTED' AND ai_auto_closed IS TRUE)",
            name="rejected_never_ai_auto_closed",
        ),
        sa.ForeignKeyConstraint(
            ["citizen_user_id"],
            ["users.user_id"],
            name="fk_grievances_citizen_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["grievance_category_master.category_id"],
            name="fk_grievances_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_grievances_department",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("grievance_id", name="pk_grievances"),
        sa.UniqueConstraint(
            "citizen_user_id",
            "idempotency_key",
            name="uq_grievances_citizen_idempotency_key",
        ),
    )

    op.create_index("ix_grievances_broad_location_taluka", "grievances", ["broad_location_taluka"])
    op.create_index("ix_grievances_category_id", "grievances", ["category_id"])
    op.create_index("ix_grievances_citizen_user_id", "grievances", ["citizen_user_id"])
    op.create_index("ix_grievances_created_at", "grievances", ["created_at"])
    op.create_index("ix_grievances_department_id", "grievances", ["department_id"])
    op.create_index("ix_grievances_policy_sensitive", "grievances", ["policy_sensitive"])
    op.create_index("ix_grievances_sla_due_at", "grievances", ["sla_due_at"])
    op.create_index("ix_grievances_status", "grievances", ["status"])

    dialect_name = op.get_bind().dialect.name
    if dialect_name == "postgresql":
        _create_postgresql_triggers()
    elif dialect_name == "sqlite":
        _create_sqlite_triggers()


def downgrade() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "postgresql":
        _drop_postgresql_triggers()
    elif dialect_name == "sqlite":
        _drop_sqlite_triggers()

    op.drop_index("ix_grievances_status", table_name="grievances")
    op.drop_index("ix_grievances_sla_due_at", table_name="grievances")
    op.drop_index("ix_grievances_policy_sensitive", table_name="grievances")
    op.drop_index("ix_grievances_department_id", table_name="grievances")
    op.drop_index("ix_grievances_created_at", table_name="grievances")
    op.drop_index("ix_grievances_citizen_user_id", table_name="grievances")
    op.drop_index("ix_grievances_category_id", table_name="grievances")
    op.drop_index("ix_grievances_broad_location_taluka", table_name="grievances")
    op.drop_table("grievances")
