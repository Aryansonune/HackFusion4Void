"""Create Phase 3 Increment 4 grievance assignments and append-only status history.

Revision ID: 0004_phase3_lifecycle
Revises: 0003_phase3_grievances
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0004_phase3_lifecycle"
down_revision: Union[str, Sequence[str], None] = "0003_phase3_grievances"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STATUS_SQL_ENUM = (
    "'SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', "
    "'IN_PROGRESS', 'RESOLVED', 'REJECTED', 'CLOSED', 'DISPUTED', 'REOPENED'"
)

IMMUTABLE_ASSIGNMENT_COLUMNS: tuple[str, ...] = (
    "assignment_id",
    "grievance_id",
    "officer_user_id",
    "department_id",
    "assigned_by_user_id",
    "assigned_by_actor_type",
    "assignment_reason",
    "assigned_at",
)


def _create_postgresql_triggers() -> None:
    checks = "\n        ".join(
        f"IF NEW.{col} IS DISTINCT FROM OLD.{col} THEN\n"
        f"            RAISE EXCEPTION 'Immutable assignment column % cannot be modified', '{col}';\n"
        f"        END IF;"
        for col in IMMUTABLE_ASSIGNMENT_COLUMNS
    )
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION prevent_assignment_immutable_update()
        RETURNS TRIGGER AS $$
        BEGIN
            IF OLD.is_active IS FALSE THEN
                RAISE EXCEPTION 'Terminated assignment % cannot be modified', OLD.assignment_id;
            END IF;
            {checks}
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_assignments_immutable_update
        BEFORE UPDATE ON grievance_assignments
        FOR EACH ROW
        EXECUTE FUNCTION prevent_assignment_immutable_update();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_assignment_delete()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Grievance assignment records cannot be deleted';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_assignments_prevent_delete
        BEFORE DELETE ON grievance_assignments
        FOR EACH ROW
        EXECUTE FUNCTION prevent_assignment_delete();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_status_history_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Grievance status history is strictly append-only';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_status_history_prevent_update
        BEFORE UPDATE ON grievance_status_history
        FOR EACH ROW
        EXECUTE FUNCTION prevent_status_history_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_status_history_prevent_delete
        BEFORE DELETE ON grievance_status_history
        FOR EACH ROW
        EXECUTE FUNCTION prevent_status_history_mutation();
        """
    )


def _drop_postgresql_triggers() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_grievance_status_history_prevent_delete "
        "ON grievance_status_history;"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_grievance_status_history_prevent_update "
        "ON grievance_status_history;"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_status_history_mutation();")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_grievance_assignments_prevent_delete "
        "ON grievance_assignments;"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_assignment_delete();")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_grievance_assignments_immutable_update "
        "ON grievance_assignments;"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_assignment_immutable_update();")


def _create_sqlite_triggers() -> None:
    conditions = "\n            OR ".join(
        f"OLD.{col} IS NOT NEW.{col}" for col in IMMUTABLE_ASSIGNMENT_COLUMNS
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_grievance_assignments_immutable_update
        BEFORE UPDATE ON grievance_assignments
        FOR EACH ROW
        WHEN (
            OLD.is_active IS FALSE
            OR {conditions}
        )
        BEGIN
            SELECT RAISE(ABORT, 'Terminated or immutable assignment fields cannot be modified');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_assignments_prevent_delete
        BEFORE DELETE ON grievance_assignments
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Grievance assignment records cannot be deleted');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_status_history_prevent_update
        BEFORE UPDATE ON grievance_status_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Grievance status history is strictly append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_grievance_status_history_prevent_delete
        BEFORE DELETE ON grievance_status_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Grievance status history is strictly append-only');
        END;
        """
    )


def _drop_sqlite_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_grievance_status_history_prevent_delete;")
    op.execute("DROP TRIGGER IF EXISTS trg_grievance_status_history_prevent_update;")
    op.execute("DROP TRIGGER IF EXISTS trg_grievance_assignments_prevent_delete;")
    op.execute("DROP TRIGGER IF EXISTS trg_grievance_assignments_immutable_update;")


def _backfill_initial_status_history(dialect_name: str) -> None:
    if dialect_name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM grievances
                    WHERE status NOT IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW')
                ) THEN
                    RAISE EXCEPTION
                        'Cannot backfill initial status history for non-initial grievance statuses';
                END IF;
            END $$;
            """
        )
        op.execute(
            """
            INSERT INTO grievance_status_history (
                history_id,
                grievance_id,
                from_status,
                to_status,
                actor_type,
                actor_user_id,
                citizen_summary,
                internal_note,
                outcome_summary,
                outcome_actor,
                outcome_at,
                created_at
            )
            SELECT
                substr(md5(g.grievance_id || ':' || g.created_at::text || ':' || 'initial'), 1, 8)
                || '-' || substr(md5(g.grievance_id || ':' || g.created_at::text || ':' || 'initial'), 9, 4)
                || '-4' || substr(md5(g.grievance_id || ':' || g.created_at::text || ':' || 'initial'), 14, 3)
                || '-a' || substr(md5(g.grievance_id || ':' || g.created_at::text || ':' || 'initial'), 18, 3)
                || '-' || substr(md5(g.grievance_id || ':' || g.created_at::text || ':' || 'initial'), 21, 12),
                g.grievance_id,
                NULL,
                g.status,
                'CITIZEN',
                g.citizen_user_id,
                CASE
                    WHEN g.status = 'UNDER_HUMAN_REVIEW'
                        THEN 'Grievance submitted and routed for human review.'
                    ELSE 'Grievance submitted and confirmed by citizen.'
                END,
                NULL,
                NULL,
                NULL,
                NULL,
                g.created_at
            FROM grievances AS g
            WHERE g.status IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW')
              AND NOT EXISTS (
                  SELECT 1
                  FROM grievance_status_history AS h
                  WHERE h.grievance_id = g.grievance_id
              );
            """
        )
        return

    if dialect_name == "sqlite":
        if not context.is_offline_mode():
            unexpected_count = int(
                op.get_bind()
                .execute(
                    sa.text(
                        "SELECT COUNT(*) FROM grievances "
                        "WHERE status NOT IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW')"
                    )
                )
                .scalar_one()
            )
            if unexpected_count > 0:
                raise RuntimeError(
                    "Cannot backfill initial status history for non-initial grievance statuses."
                )

        op.execute(
            """
            INSERT INTO grievance_status_history (
                history_id,
                grievance_id,
                from_status,
                to_status,
                actor_type,
                actor_user_id,
                citizen_summary,
                internal_note,
                outcome_summary,
                outcome_actor,
                outcome_at,
                created_at
            )
            SELECT
                lower(
                    hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-4'
                    || substr(hex(randomblob(2)), 2) || '-'
                    || substr('89ab', abs(random()) % 4 + 1, 1)
                    || substr(hex(randomblob(2)), 2) || '-' || hex(randomblob(6))
                ),
                g.grievance_id,
                NULL,
                g.status,
                'CITIZEN',
                g.citizen_user_id,
                CASE
                    WHEN g.status = 'UNDER_HUMAN_REVIEW'
                        THEN 'Grievance submitted and routed for human review.'
                    ELSE 'Grievance submitted and confirmed by citizen.'
                END,
                NULL,
                NULL,
                NULL,
                NULL,
                g.created_at
            FROM grievances AS g
            WHERE g.status IN ('SUBMITTED', 'UNDER_HUMAN_REVIEW')
              AND NOT EXISTS (
                  SELECT 1
                  FROM grievance_status_history AS h
                  WHERE h.grievance_id = g.grievance_id
              );
            """
        )


def upgrade() -> None:
    op.create_table(
        "grievance_assignments",
        sa.Column("assignment_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("officer_user_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("assigned_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("assigned_by_actor_type", sa.String(length=32), nullable=False),
        sa.Column("assignment_reason", sa.Text(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("ended_reason", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "assigned_by_actor_type IN ('ADMIN', 'AI_SYSTEM')",
            name="valid_assigned_by_actor_type",
        ),
        sa.CheckConstraint(
            "(assigned_by_actor_type = 'AI_SYSTEM' AND assigned_by_user_id IS NULL) "
            "OR (assigned_by_actor_type = 'ADMIN' AND assigned_by_user_id IS NOT NULL)",
            name="assigned_by_actor_consistency",
        ),
        sa.CheckConstraint(
            "ended_reason IS NULL OR ended_reason IN ("
            "'REASSIGNED', 'RESOLVED', 'REJECTED', 'DISPUTE_REOPENED', "
            "'OFFICER_DEACTIVATED', 'OFFICER_DEMOTED', 'OFFICER_DEPT_CHANGED', "
            "'CLEARANCE_REVOKED')",
            name="valid_ended_reason",
        ),
        sa.CheckConstraint(
            "(is_active IS TRUE AND ended_at IS NULL AND ended_reason IS NULL AND ended_by_user_id IS NULL) "
            "OR (is_active IS FALSE AND ended_at IS NOT NULL AND ended_at >= assigned_at "
            "AND ended_reason IS NOT NULL)",
            name="active_ended_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_assignments_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["officer_user_id"],
            ["users.user_id"],
            name="fk_assignments_officer_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_assignments_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.user_id"],
            name="fk_assignments_assigned_by_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ended_by_user_id"],
            ["users.user_id"],
            name="fk_assignments_ended_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("assignment_id", name="pk_grievance_assignments"),
    )
    op.create_index(
        "ix_grievance_assignments_department_id",
        "grievance_assignments",
        ["department_id"],
    )
    op.create_index(
        "ix_grievance_assignments_grievance_id",
        "grievance_assignments",
        ["grievance_id"],
    )
    op.create_index(
        "ix_grievance_assignments_officer_user_id",
        "grievance_assignments",
        ["officer_user_id"],
    )
    op.create_index(
        "uq_grievance_assignments_one_active",
        "grievance_assignments",
        ["grievance_id"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
        sqlite_where=sa.text("is_active = 1"),
    )

    op.create_table(
        "grievance_status_history",
        sa.Column("history_id", sa.String(length=36), nullable=False),
        sa.Column("grievance_id", sa.String(length=36), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("citizen_summary", sa.Text(), nullable=False),
        sa.Column("internal_note", sa.Text(), nullable=True),
        sa.Column("outcome_summary", sa.Text(), nullable=True),
        sa.Column("outcome_actor", sa.String(length=32), nullable=True),
        sa.Column("outcome_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"from_status IS NULL OR from_status IN ({_STATUS_SQL_ENUM})",
            name="valid_from_status",
        ),
        sa.CheckConstraint(
            f"to_status IN ({_STATUS_SQL_ENUM})",
            name="valid_to_status",
        ),
        sa.CheckConstraint(
            "actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN', 'AI_SYSTEM')",
            name="valid_actor_type",
        ),
        sa.CheckConstraint(
            "(actor_type = 'AI_SYSTEM' AND actor_user_id IS NULL) "
            "OR (actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN') AND actor_user_id IS NOT NULL)",
            name="actor_user_consistency",
        ),
        sa.CheckConstraint(
            "outcome_actor IS NULL OR outcome_actor IN ('HUMAN_OFFICER', 'ADMIN_SUPERVISOR')",
            name="valid_outcome_actor",
        ),
        sa.CheckConstraint(
            "(to_status IN ('RESOLVED', 'REJECTED') AND outcome_summary IS NOT NULL AND outcome_actor IS NOT NULL) "
            "OR (to_status NOT IN ('RESOLVED', 'REJECTED') AND outcome_summary IS NULL "
            "AND outcome_actor IS NULL AND outcome_at IS NULL)",
            name="outcome_snapshot_matches_status",
        ),
        sa.CheckConstraint(
            "(to_status = 'RESOLVED' AND outcome_at IS NOT NULL) "
            "OR (to_status != 'RESOLVED' AND outcome_at IS NULL)",
            name="outcome_at_only_when_resolved",
        ),
        sa.ForeignKeyConstraint(
            ["grievance_id"],
            ["grievances.grievance_id"],
            name="fk_status_history_grievance",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.user_id"],
            name="fk_status_history_actor_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("history_id", name="pk_grievance_status_history"),
    )
    op.create_index(
        "ix_grievance_status_history_created_at",
        "grievance_status_history",
        ["created_at"],
    )
    op.create_index(
        "ix_grievance_status_history_grievance_id",
        "grievance_status_history",
        ["grievance_id"],
    )

    dialect_name = op.get_bind().dialect.name
    _backfill_initial_status_history(dialect_name)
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

    op.drop_index(
        "ix_grievance_status_history_grievance_id",
        table_name="grievance_status_history",
    )
    op.drop_index(
        "ix_grievance_status_history_created_at",
        table_name="grievance_status_history",
    )
    op.drop_table("grievance_status_history")

    op.drop_index(
        "uq_grievance_assignments_one_active",
        table_name="grievance_assignments",
    )
    op.drop_index(
        "ix_grievance_assignments_officer_user_id",
        table_name="grievance_assignments",
    )
    op.drop_index(
        "ix_grievance_assignments_grievance_id",
        table_name="grievance_assignments",
    )
    op.drop_index(
        "ix_grievance_assignments_department_id",
        table_name="grievance_assignments",
    )
    op.drop_table("grievance_assignments")
