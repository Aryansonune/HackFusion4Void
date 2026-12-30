"""Add Extension 1 versioned live policy snapshot tables and faithful V1 baseline seed.

Revision ID: 0020_ext1_live_policy_versioning
Revises: 0019_phase418_refresh_tokens
Create Date: 2026-12-29 23:30:00
"""

from datetime import datetime, timezone
import hashlib
import json
from typing import Sequence, Union
import uuid

from alembic import context, op
import sqlalchemy as sa

revision: str = "0020_ext1_live_policy_versioning"
down_revision: Union[str, Sequence[str], None] = "0019_phase418_refresh_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

V1_VERSION_ID = str(uuid.uuid5(uuid.NAMESPACE_DNS, "hackfusion.ext1.policy.V1"))


def _seed_v1_baseline(conn: sa.Connection) -> None:
    """Seed V1 ACTIVE policy snapshot faithfully from existing V1 catalog tables."""
    if context.is_offline_mode():
        return
    dept_rows = conn.execute(
        sa.text(
            "SELECT department_id, department_name, service_scope, jurisdiction_type, "
            "jurisdiction_mapping, contact_email_demo, contact_channel, mock_webhook_id, "
            "is_real_contact, notes "
            "FROM department_directory ORDER BY department_id"
        )
    ).mappings().all()

    cat_rows = conn.execute(
        sa.text(
            "SELECT category_id, category, subcategory, responsible_department_id, "
            "responsible_department, default_assignee, sla_days, sensitive, identity_hiding, "
            "default_priority, auto_resolution_allowed, policy_note "
            "FROM grievance_category_master ORDER BY category_id"
        )
    ).mappings().all()

    canonical_payload = json.dumps(
        {
            "version_code": "V1",
            "departments": [dict(r) for r in dept_rows],
            "categories": [dict(r) for r in cat_rows],
        },
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    content_hash = hashlib.sha256(canonical_payload).hexdigest()
    now = datetime.now(timezone.utc)

    conn.execute(
        sa.text(
            "INSERT INTO policy_versions "
            "(version_id, version_code, policy_scope, status, import_request_id, content_hash, "
            "created_at, validated_at, activated_at) "
            "VALUES (:version_id, 'V1', 'GLOBAL', 'ACTIVE', 'v1-baseline-seed', :content_hash, "
            ":now, :now, :now)"
        ),
        {
            "version_id": V1_VERSION_ID,
            "content_hash": content_hash,
            "now": now,
        },
    )

    for d in dept_rows:
        row_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"V1:dept:{d['department_id']}"))
        conn.execute(
            sa.text(
                "INSERT INTO policy_departments "
                "(id, policy_version_id, department_id, department_name, service_scope, "
                "jurisdiction_type, jurisdiction_mapping, contact_email_demo, contact_channel, "
                "mock_webhook_id, is_real_contact, notes) "
                "VALUES (:id, :policy_version_id, :department_id, :department_name, :service_scope, "
                ":jurisdiction_type, :jurisdiction_mapping, :contact_email_demo, :contact_channel, "
                ":mock_webhook_id, :is_real_contact, :notes)"
            ),
            {
                "id": row_id,
                "policy_version_id": V1_VERSION_ID,
                "department_id": d["department_id"],
                "department_name": d["department_name"],
                "service_scope": d["service_scope"],
                "jurisdiction_type": d["jurisdiction_type"],
                "jurisdiction_mapping": d["jurisdiction_mapping"],
                "contact_email_demo": d["contact_email_demo"],
                "contact_channel": d["contact_channel"],
                "mock_webhook_id": d["mock_webhook_id"],
                "is_real_contact": bool(d["is_real_contact"]),
                "notes": d["notes"],
            },
        )

    for c in cat_rows:
        row_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"V1:cat:{c['category_id']}"))
        conn.execute(
            sa.text(
                "INSERT INTO policy_categories "
                "(id, policy_version_id, category_id, category, subcategory, "
                "responsible_department_id, responsible_department, default_assignee, "
                "sla_days, sensitive, identity_hiding, default_priority, "
                "auto_resolution_allowed, policy_note, required_fields, evidence_mode, escalation_hours) "
                "VALUES (:id, :policy_version_id, :category_id, :category, :subcategory, "
                ":responsible_department_id, :responsible_department, :default_assignee, "
                ":sla_days, :sensitive, :identity_hiding, :default_priority, "
                ":auto_resolution_allowed, :policy_note, '', NULL, NULL)"
            ),
            {
                "id": row_id,
                "policy_version_id": V1_VERSION_ID,
                "category_id": c["category_id"],
                "category": c["category"],
                "subcategory": c["subcategory"],
                "responsible_department_id": c["responsible_department_id"],
                "responsible_department": c["responsible_department"],
                "default_assignee": c["default_assignee"],
                "sla_days": int(c["sla_days"]),
                "sensitive": bool(c["sensitive"]),
                "identity_hiding": bool(c["identity_hiding"]),
                "default_priority": c["default_priority"],
                "auto_resolution_allowed": bool(c["auto_resolution_allowed"]),
                "policy_note": c["policy_note"],
            },
        )


def upgrade() -> None:
    op.create_table(
        "policy_versions",
        sa.Column("version_id", sa.String(length=36), nullable=False),
        sa.Column("version_code", sa.String(length=32), nullable=False),
        sa.Column("policy_scope", sa.String(length=32), nullable=False, server_default="GLOBAL"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="IMPORTED"),
        sa.Column("import_request_id", sa.String(length=128), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("initiating_admin_id", sa.String(length=36), nullable=True),
        sa.Column("previous_active_version_id", sa.String(length=36), nullable=True),
        sa.Column("validation_errors_json", sa.JSON(), nullable=True),
        sa.Column("activation_result_json", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('IMPORTED', 'VALIDATED', 'ACTIVE', 'SUPERSEDED', 'REJECTED')",
            name="valid_policy_version_status",
        ),
        sa.ForeignKeyConstraint(
            ["initiating_admin_id"],
            ["users.user_id"],
            name="fk_policy_versions_admin_user",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["previous_active_version_id"],
            ["policy_versions.version_id"],
            name="fk_policy_versions_prev_active",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("version_id"),
        sa.UniqueConstraint("version_code", name="uq_policy_versions_version_code"),
    )
    op.create_index("ix_policy_versions_status", "policy_versions", ["status"], unique=False)
    op.create_index(
        "ix_policy_versions_import_request_id",
        "policy_versions",
        ["import_request_id"],
        unique=False,
    )
    op.create_index(
        "uq_policy_versions_one_active_per_scope",
        "policy_versions",
        ["policy_scope"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "policy_departments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["policy_versions.version_id"],
            name="fk_policy_departments_version",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "policy_version_id",
            "department_id",
            name="uq_policy_departments_version_dept",
        ),
    )
    op.create_index(
        "ix_policy_departments_policy_version_id",
        "policy_departments",
        ["policy_version_id"],
        unique=False,
    )

    op.create_table(
        "policy_fields",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("field_id", sa.String(length=64), nullable=False),
        sa.Column("prompt", sa.String(length=255), nullable=False),
        sa.Column("field_type", sa.String(length=24), nullable=False),
        sa.Column("constraint_expr", sa.String(length=255), nullable=False, server_default=""),
        sa.CheckConstraint(
            "field_type IN ('text', 'integer', 'boolean', 'enum')",
            name="valid_policy_field_type",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["policy_versions.version_id"],
            name="fk_policy_fields_version",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "policy_version_id",
            "field_id",
            name="uq_policy_fields_version_field",
        ),
    )
    op.create_index(
        "ix_policy_fields_policy_version_id",
        "policy_fields",
        ["policy_version_id"],
        unique=False,
    )

    op.create_table(
        "policy_categories",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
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
        sa.Column("required_fields", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_mode", sa.String(length=32), nullable=True),
        sa.Column("escalation_hours", sa.String(length=32), nullable=True),
        sa.CheckConstraint("sla_days > 0", name="ck_policy_categories_sla_days_positive"),
        sa.CheckConstraint(
            "evidence_mode IS NULL OR evidence_mode IN ('before_after', 'officer_note')",
            name="ck_policy_categories_evidence_mode",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["policy_versions.version_id"],
            name="fk_policy_categories_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id", "responsible_department_id"],
            ["policy_departments.policy_version_id", "policy_departments.department_id"],
            name="fk_policy_categories_version_dept",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "policy_version_id",
            "category_id",
            name="uq_policy_categories_version_cat",
        ),
    )
    op.create_index(
        "ix_policy_categories_policy_version_id",
        "policy_categories",
        ["policy_version_id"],
        unique=False,
    )

    op.create_table(
        "policy_local_rules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("taluka", sa.String(length=128), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=False),
        sa.Column("sla_days", sa.Integer(), nullable=False),
        sa.Column("require_review", sa.Boolean(), nullable=False),
        sa.CheckConstraint("sla_days > 0", name="ck_policy_local_rules_sla_days_positive"),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["policy_versions.version_id"],
            name="fk_policy_local_rules_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id", "category_id"],
            ["policy_categories.policy_version_id", "policy_categories.category_id"],
            name="fk_policy_local_rules_version_cat",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id", "department_id"],
            ["policy_departments.policy_version_id", "policy_departments.department_id"],
            name="fk_policy_local_rules_version_dept",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "policy_version_id",
            "category_id",
            "taluka",
            name="uq_policy_local_rules_version_cat_taluka",
        ),
    )
    op.create_index(
        "ix_policy_local_rules_policy_version_id",
        "policy_local_rules",
        ["policy_version_id"],
        unique=False,
    )

    _seed_v1_baseline(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_policy_local_rules_policy_version_id", table_name="policy_local_rules")
    op.drop_table("policy_local_rules")
    op.drop_index("ix_policy_categories_policy_version_id", table_name="policy_categories")
    op.drop_table("policy_categories")
    op.drop_index("ix_policy_fields_policy_version_id", table_name="policy_fields")
    op.drop_table("policy_fields")
    op.drop_index("ix_policy_departments_policy_version_id", table_name="policy_departments")
    op.drop_table("policy_departments")
    op.drop_index("uq_policy_versions_one_active_per_scope", table_name="policy_versions")
    op.drop_index("ix_policy_versions_import_request_id", table_name="policy_versions")
    op.drop_index("ix_policy_versions_status", table_name="policy_versions")
    op.drop_table("policy_versions")
