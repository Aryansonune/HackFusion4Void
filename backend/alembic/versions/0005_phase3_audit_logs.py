"""Create Phase 3 Increment 5 append-only audit_logs table and immutability triggers.

Revision ID: 0005_phase3_audit_logs
Revises: 0004_phase3_lifecycle
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "0005_phase3_audit_logs"
down_revision: Union[str, Sequence[str], None] = "0004_phase3_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_postgresql_triggers() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Audit logs are strictly append-only';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_prevent_update
        BEFORE UPDATE ON audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_prevent_delete
        BEFORE DELETE ON audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )


def _drop_postgresql_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_prevent_delete ON audit_logs;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_prevent_update ON audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_mutation();")


def _create_sqlite_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_prevent_update
        BEFORE UPDATE ON audit_logs
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Audit logs are strictly append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_prevent_delete
        BEFORE DELETE ON audit_logs
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Audit logs are strictly append-only');
        END;
        """
    )


def _drop_sqlite_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_prevent_delete;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_prevent_update;")


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("audit_id", sa.String(length=36), nullable=False),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column(
            "retention_class",
            sa.String(length=16),
            server_default=sa.text("'STANDARD'"),
            nullable=False,
        ),
        sa.Column(
            "is_identity_protected",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "metadata_json",
            sa.JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("agent_name", sa.String(length=64), nullable=True),
        sa.Column("model_name", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN', 'AI_SYSTEM', 'ANONYMOUS', 'SYSTEM')",
            name="valid_audit_actor_type",
        ),
        sa.CheckConstraint(
            "(actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN') AND actor_user_id IS NOT NULL) "
            "OR (actor_type IN ('AI_SYSTEM', 'ANONYMOUS', 'SYSTEM') AND actor_user_id IS NULL)",
            name="audit_actor_user_consistency",
        ),
        sa.CheckConstraint(
            "resource_type IN ('AUTH', 'USER', 'GRIEVANCE', 'ASSIGNMENT', 'POLICY', 'WORKFLOW')",
            name="valid_audit_resource_type",
        ),
        sa.CheckConstraint(
            "outcome IN ('SUCCESS', 'FAILURE', 'DENIED')",
            name="valid_audit_outcome",
        ),
        sa.CheckConstraint(
            "retention_class IN ('STANDARD', 'PROTECTED')",
            name="valid_audit_retention_class",
        ),
        sa.CheckConstraint(
            "(is_identity_protected IS FALSE) OR (retention_class = 'PROTECTED')",
            name="identity_protected_requires_protected_retention",
        ),
        sa.CheckConstraint(
            "(actor_type = 'AI_SYSTEM') OR (agent_name IS NULL AND model_name IS NULL)",
            name="ai_metadata_only_for_ai_system",
        ),
        sa.CheckConstraint(
            "length(trim(action)) > 0",
            name="non_blank_audit_action",
        ),
        sa.CheckConstraint(
            "length(trim(summary)) > 0",
            name="non_blank_audit_summary",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.user_id"],
            name="fk_audit_logs_actor_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("audit_id", name="pk_audit_logs"),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    op.create_index("ix_audit_logs_correlation_id", "audit_logs", ["correlation_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_index(
        "ix_audit_logs_created_at_audit_id",
        "audit_logs",
        ["created_at", "audit_id"],
    )
    op.create_index("ix_audit_logs_outcome", "audit_logs", ["outcome"])
    op.create_index(
        "ix_audit_logs_resource",
        "audit_logs",
        ["resource_type", "resource_id"],
    )
    op.create_index(
        "ix_audit_logs_retention_created",
        "audit_logs",
        ["retention_class", "created_at"],
    )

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

    op.drop_index("ix_audit_logs_retention_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_resource", table_name="audit_logs")
    op.drop_index("ix_audit_logs_outcome", table_name="audit_logs")
    op.drop_index("ix_audit_logs_created_at_audit_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_index("ix_audit_logs_correlation_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_user_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_table("audit_logs")
