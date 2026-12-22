"""Create Phase 4.2 intake_drafts and intake_turns tables and expand grievance languages.

Revision ID: 0006_phase4_intake_drafts
Revises: 0005_phase3_audit_logs
Create Date: 2026-12-13 15:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_phase4_intake_drafts"
down_revision: Union[str, Sequence[str], None] = "0005_phase3_audit_logs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_INPUT_LANGUAGE_CHECK = "input_language IN ('en', 'hi', 'mr', 'mixed')"
NEW_INPUT_LANGUAGE_CHECK = (
    "input_language IN ('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed')"
)

# Must remain identical to 0003_phase3_grievances.py when recreating SQLite grievances triggers.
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


def _create_sqlite_grievance_triggers() -> None:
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


def _drop_sqlite_grievance_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_prevent_delete;")
    op.execute("DROP TRIGGER IF EXISTS trg_grievances_immutable_update;")


def _replace_grievance_language_constraint(expression: str) -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "sqlite":
        _drop_sqlite_grievance_triggers()
        with op.batch_alter_table("grievances", recreate="always") as batch_op:
            batch_op.drop_constraint("valid_input_language", type_="check")
            batch_op.create_check_constraint("valid_input_language", expression)
        _create_sqlite_grievance_triggers()
    else:
        op.drop_constraint("valid_input_language", "grievances", type_="check")
        op.create_check_constraint("valid_input_language", "grievances", expression)


def upgrade() -> None:
    _replace_grievance_language_constraint(NEW_INPUT_LANGUAGE_CHECK)

    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

    op.create_table(
        "intake_drafts",
        sa.Column("draft_id", sa.String(length=36), nullable=False),
        sa.Column("citizen_user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "turn_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("candidate_category_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("complaint_text", sa.Text(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=True),
        sa.Column("detected_language", sa.String(length=16), nullable=False),
        sa.Column("language_confidence", sa.Float(), nullable=True),
        sa.Column("language_uncertainty_reason", sa.String(length=255), nullable=True),
        sa.Column("citizen_confirmed_language", sa.String(length=16), nullable=True),
        sa.Column("broad_location_taluka", sa.String(length=128), nullable=True),
        sa.Column("broad_location_locality", sa.String(length=128), nullable=True),
        sa.Column("location_district", sa.String(length=128), nullable=True),
        sa.Column("location_state", sa.String(length=128), nullable=True),
        sa.Column("location_uncertainty_note", sa.String(length=255), nullable=True),
        sa.Column("suggested_urgency", sa.String(length=16), nullable=True),
        sa.Column("urgency_evidence", sa.Text(), nullable=True),
        sa.Column("extraction_confidence", sa.Float(), nullable=True),
        sa.Column("missing_details_json", json_type, nullable=False),
        sa.Column("clarification_questions_json", json_type, nullable=False),
        sa.Column("uncertainties_json", json_type, nullable=False),
        sa.Column("submitted_grievance_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'READY_FOR_REVIEW', 'CONFIRMED_SUBMITTED', 'ABANDONED')",
            name="valid_intake_draft_status",
        ),
        sa.CheckConstraint("turn_count >= 0", name="intake_turn_count_non_negative"),
        sa.CheckConstraint(
            "detected_language IN ('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed', 'uncertain')",
            name="valid_intake_detected_language",
        ),
        sa.CheckConstraint(
            "citizen_confirmed_language IS NULL OR citizen_confirmed_language IN "
            "('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed')",
            name="valid_intake_confirmed_language",
        ),
        sa.CheckConstraint(
            "language_confidence IS NULL OR (language_confidence >= 0.0 AND language_confidence <= 1.0)",
            name="valid_intake_language_confidence",
        ),
        sa.CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence >= 0.0 AND extraction_confidence <= 1.0)",
            name="valid_intake_extraction_confidence",
        ),
        sa.CheckConstraint(
            "suggested_urgency IS NULL OR suggested_urgency IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'UNCERTAIN')",
            name="valid_intake_suggested_urgency",
        ),
        sa.CheckConstraint(
            "(status != 'CONFIRMED_SUBMITTED') OR (submitted_grievance_id IS NOT NULL AND confirmed_at IS NOT NULL)",
            name="confirmed_draft_requires_grievance_link",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_category_id"],
            ["grievance_category_master.category_id"],
            name="fk_intake_drafts_category",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["citizen_user_id"],
            ["users.user_id"],
            name="fk_intake_drafts_citizen_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submitted_grievance_id"],
            ["grievances.grievance_id"],
            name="fk_intake_drafts_submitted_grievance",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("draft_id", name="pk_intake_drafts"),
        sa.UniqueConstraint("submitted_grievance_id", name="uq_intake_drafts_submitted_grievance"),
    )
    op.create_index(
        "ix_intake_drafts_citizen_user_id",
        "intake_drafts",
        ["citizen_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_intake_drafts_citizen_updated",
        "intake_drafts",
        ["citizen_user_id", "updated_at"],
        unique=False,
    )

    op.create_table(
        "intake_turns",
        sa.Column("turn_id", sa.String(length=36), nullable=False),
        sa.Column("draft_id", sa.String(length=36), nullable=False),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("input_modality", sa.String(length=16), nullable=False),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=True),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("audio_mime_type", sa.String(length=64), nullable=True),
        sa.Column("audio_duration_seconds", sa.Float(), nullable=True),
        sa.Column("speech_provider", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("turn_index >= 1", name="intake_turn_index_positive"),
        sa.CheckConstraint(
            "role IN ('CITIZEN', 'ASSISTANT')",
            name="valid_intake_turn_role",
        ),
        sa.CheckConstraint(
            "input_modality IN ('TEXT', 'VOICE', 'EDIT')",
            name="valid_intake_turn_modality",
        ),
        sa.CheckConstraint(
            "detected_language IS NULL OR detected_language IN "
            "('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed', 'uncertain')",
            name="valid_intake_turn_language",
        ),
        sa.CheckConstraint(
            "audio_duration_seconds IS NULL OR audio_duration_seconds >= 0.0",
            name="valid_intake_turn_audio_duration",
        ),
        sa.ForeignKeyConstraint(
            ["draft_id"],
            ["intake_drafts.draft_id"],
            name="fk_intake_turns_draft",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("turn_id", name="pk_intake_turns"),
        sa.UniqueConstraint("draft_id", "turn_index", name="uq_intake_turns_draft_turn_index"),
    )
    op.create_index(
        "ix_intake_turns_draft_id",
        "intake_turns",
        ["draft_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_intake_turns_draft_id", table_name="intake_turns")
    op.drop_table("intake_turns")
    op.drop_index("ix_intake_drafts_citizen_updated", table_name="intake_drafts")
    op.drop_index("ix_intake_drafts_citizen_user_id", table_name="intake_drafts")
    op.drop_table("intake_drafts")
    _replace_grievance_language_constraint(OLD_INPUT_LANGUAGE_CHECK)
