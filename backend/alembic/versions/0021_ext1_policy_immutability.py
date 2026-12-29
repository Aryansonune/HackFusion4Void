"""Enforce DB-level immutability on ACTIVE/SUPERSEDED policy snapshots and lifecycle transitions.

Revision ID: 0021_ext1_policy_snapshot_immutability
Revises: 0020_ext1_live_policy_versioning
Create Date: 2026-12-29 23:45:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0021_ext1_policy_immutability"
down_revision: Union[str, Sequence[str], None] = "0020_ext1_live_policy_versioning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SNAPSHOT_TABLES: tuple[str, ...] = (
    "policy_departments",
    "policy_fields",
    "policy_categories",
    "policy_local_rules",
)


def _upgrade_postgresql() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_policy_version_lifecycle()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'IMPORTED' AND NEW.status IN ('VALIDATED', 'REJECTED') THEN
                    RETURN NEW;
                ELSIF OLD.status = 'VALIDATED' AND NEW.status IN ('ACTIVE', 'REJECTED') THEN
                    RETURN NEW;
                ELSIF OLD.status = 'ACTIVE' AND NEW.status = 'SUPERSEDED' THEN
                    RETURN NEW;
                ELSE
                    RAISE EXCEPTION 'Invalid policy lifecycle transition: % -> %', OLD.status, NEW.status;
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_policy_versions_lifecycle
        BEFORE UPDATE ON policy_versions
        FOR EACH ROW
        EXECUTE FUNCTION enforce_policy_version_lifecycle();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_immutable_policy_snapshot_mutation()
        RETURNS TRIGGER AS $$
        DECLARE
            target_version_id VARCHAR(36);
            parent_status VARCHAR(24);
        BEGIN
            IF TG_OP = 'INSERT' THEN
                target_version_id := NEW.policy_version_id;
            ELSE
                target_version_id := OLD.policy_version_id;
            END IF;

            SELECT status INTO parent_status
            FROM policy_versions
            WHERE version_id = target_version_id;

            IF parent_status IN ('ACTIVE', 'SUPERSEDED') THEN
                RAISE EXCEPTION 'Immutable policy snapshot (%) cannot be modified once %', target_version_id, parent_status;
            END IF;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    for tbl in SNAPSHOT_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{tbl}_immutable
            BEFORE INSERT OR UPDATE OR DELETE ON {tbl}
            FOR EACH ROW
            EXECUTE FUNCTION prevent_immutable_policy_snapshot_mutation();
            """
        )


def _downgrade_postgresql() -> None:
    for tbl in SNAPSHOT_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_immutable ON {tbl};")
    op.execute("DROP FUNCTION IF EXISTS prevent_immutable_policy_snapshot_mutation();")
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_lifecycle ON policy_versions;")
    op.execute("DROP FUNCTION IF EXISTS enforce_policy_version_lifecycle();")


def _upgrade_sqlite() -> None:
    op.execute(
        """
        CREATE TRIGGER trg_policy_versions_lifecycle
        BEFORE UPDATE ON policy_versions
        FOR EACH ROW
        WHEN (OLD.status IS NOT NEW.status)
        BEGIN
            SELECT CASE
                WHEN OLD.status = 'IMPORTED' AND NEW.status IN ('VALIDATED', 'REJECTED') THEN NULL
                WHEN OLD.status = 'VALIDATED' AND NEW.status IN ('ACTIVE', 'REJECTED') THEN NULL
                WHEN OLD.status = 'ACTIVE' AND NEW.status = 'SUPERSEDED' THEN NULL
                ELSE RAISE(ABORT, 'Invalid policy lifecycle transition')
            END;
        END;
        """
    )

    for tbl in SNAPSHOT_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{tbl}_immutable_insert
            BEFORE INSERT ON {tbl}
            FOR EACH ROW
            WHEN (
                (SELECT status FROM policy_versions WHERE version_id = NEW.policy_version_id) IN ('ACTIVE', 'SUPERSEDED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Immutable policy snapshot cannot be modified once ACTIVE or SUPERSEDED');
            END;
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_{tbl}_immutable_update
            BEFORE UPDATE ON {tbl}
            FOR EACH ROW
            WHEN (
                (SELECT status FROM policy_versions WHERE version_id = OLD.policy_version_id) IN ('ACTIVE', 'SUPERSEDED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Immutable policy snapshot cannot be modified once ACTIVE or SUPERSEDED');
            END;
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_{tbl}_immutable_delete
            BEFORE DELETE ON {tbl}
            FOR EACH ROW
            WHEN (
                (SELECT status FROM policy_versions WHERE version_id = OLD.policy_version_id) IN ('ACTIVE', 'SUPERSEDED')
            )
            BEGIN
                SELECT RAISE(ABORT, 'Immutable policy snapshot cannot be deleted once ACTIVE or SUPERSEDED');
            END;
            """
        )


def _downgrade_sqlite() -> None:
    for tbl in SNAPSHOT_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_immutable_delete;")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_immutable_update;")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_immutable_insert;")
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_lifecycle;")


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _upgrade_postgresql()
    else:
        _upgrade_sqlite()


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _downgrade_postgresql()
    else:
        _downgrade_sqlite()
