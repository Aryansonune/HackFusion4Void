"""Versioned live policy snapshot ORM models (Extension 1)."""

from datetime import datetime
from enum import Enum
from typing import Any
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class PolicyVersionStatus(str, Enum):
    """Lifecycle states for a complete policy snapshot version."""

    IMPORTED = "IMPORTED"
    VALIDATED = "VALIDATED"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    REJECTED = "REJECTED"


ALLOWED_POLICY_LIFECYCLE_TRANSITIONS: dict[PolicyVersionStatus, frozenset[PolicyVersionStatus]] = {
    PolicyVersionStatus.IMPORTED: frozenset(
        {PolicyVersionStatus.VALIDATED, PolicyVersionStatus.REJECTED}
    ),
    PolicyVersionStatus.VALIDATED: frozenset(
        {PolicyVersionStatus.ACTIVE, PolicyVersionStatus.REJECTED}
    ),
    PolicyVersionStatus.ACTIVE: frozenset({PolicyVersionStatus.SUPERSEDED}),
    PolicyVersionStatus.SUPERSEDED: frozenset(),
    PolicyVersionStatus.REJECTED: frozenset(),
}


class InvalidPolicyLifecycleTransitionError(ValueError):
    """Raised when an invalid policy version lifecycle transition is attempted."""


def validate_policy_lifecycle_transition(
    current: PolicyVersionStatus | str,
    target: PolicyVersionStatus | str,
) -> PolicyVersionStatus:
    """Validate and return the target lifecycle status for a policy version."""
    curr_enum = PolicyVersionStatus(current)
    target_enum = PolicyVersionStatus(target)
    if target_enum not in ALLOWED_POLICY_LIFECYCLE_TRANSITIONS[curr_enum]:
        raise InvalidPolicyLifecycleTransitionError(
            f"Invalid policy lifecycle transition: {curr_enum.value} -> {target_enum.value}"
        )
    return target_enum


class PolicyVersion(Base):
    """Top-level metadata, lifecycle status, and audit record for a policy snapshot."""

    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("version_code", name="uq_policy_versions_version_code"),
        CheckConstraint(
            "status IN ('IMPORTED', 'VALIDATED', 'ACTIVE', 'SUPERSEDED', 'REJECTED')",
            name="valid_policy_version_status",
        ),
        Index(
            "uq_policy_versions_one_active_per_scope",
            "policy_scope",
            unique=True,
            sqlite_where=sa.text("status = 'ACTIVE'"),
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        Index("ix_policy_versions_status", "status"),
        Index("ix_policy_versions_import_request_id", "import_request_id"),
    )

    version_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    version_code: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="GLOBAL")
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=PolicyVersionStatus.IMPORTED.value,
    )
    import_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    initiating_admin_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_policy_versions_admin_user",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    previous_active_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_policy_versions_prev_active",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    validation_errors_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    activation_result_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        default=utc_now,
    )
    validated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class PolicyDepartment(Base):
    """Version-scoped snapshot of department_directory.csv."""

    __tablename__ = "policy_departments"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "department_id",
            name="uq_policy_departments_version_dept",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_policy_departments_version",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    department_name: Mapped[str] = mapped_column(String(255), nullable=False)
    service_scope: Mapped[str] = mapped_column(Text, nullable=False)
    jurisdiction_type: Mapped[str] = mapped_column(String(64), nullable=False)
    jurisdiction_mapping: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email_demo: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_channel: Mapped[str] = mapped_column(String(128), nullable=False)
    mock_webhook_id: Mapped[str] = mapped_column(String(64), nullable=False)
    is_real_contact: Mapped[bool] = mapped_column(Boolean, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)


class PolicyField(Base):
    """Version-scoped snapshot of fields.csv."""

    __tablename__ = "policy_fields"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "field_id",
            name="uq_policy_fields_version_field",
        ),
        CheckConstraint(
            "field_type IN ('text', 'integer', 'boolean', 'enum')",
            name="valid_policy_field_type",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_policy_fields_version",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    field_id: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[str] = mapped_column(String(255), nullable=False)
    field_type: Mapped[str] = mapped_column(String(24), nullable=False)
    constraint_expr: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class PolicyCategory(Base):
    """Version-scoped snapshot of grievance_category_master.csv."""

    __tablename__ = "policy_categories"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "category_id",
            name="uq_policy_categories_version_cat",
        ),
        ForeignKeyConstraint(
            ["policy_version_id", "responsible_department_id"],
            ["policy_departments.policy_version_id", "policy_departments.department_id"],
            name="fk_policy_categories_version_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sla_days > 0", name="ck_policy_categories_sla_days_positive"),
        CheckConstraint(
            "evidence_mode IS NULL OR evidence_mode IN ('before_after', 'officer_note')",
            name="ck_policy_categories_evidence_mode",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_policy_categories_version",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False)
    subcategory: Mapped[str] = mapped_column(String(255), nullable=False)
    responsible_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    responsible_department: Mapped[str] = mapped_column(String(255), nullable=False)
    default_assignee: Mapped[str] = mapped_column(String(255), nullable=False)
    sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False)
    identity_hiding: Mapped[bool] = mapped_column(Boolean, nullable=False)
    default_priority: Mapped[str] = mapped_column(String(32), nullable=False)
    auto_resolution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_note: Mapped[str] = mapped_column(Text, nullable=False)
    required_fields: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    escalation_hours: Mapped[str | None] = mapped_column(String(32), nullable=True)


class PolicyLocalRule(Base):
    """Version-scoped snapshot of local_rules.csv keyed by (policy_version_id, category_id, taluka)."""

    __tablename__ = "policy_local_rules"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "category_id",
            "taluka",
            name="uq_policy_local_rules_version_cat_taluka",
        ),
        ForeignKeyConstraint(
            ["policy_version_id", "category_id"],
            ["policy_categories.policy_version_id", "policy_categories.category_id"],
            name="fk_policy_local_rules_version_cat",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["policy_version_id", "department_id"],
            ["policy_departments.policy_version_id", "policy_departments.department_id"],
            name="fk_policy_local_rules_version_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sla_days > 0", name="ck_policy_local_rules_sla_days_positive"),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_policy_local_rules_version",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    taluka: Mapped[str] = mapped_column(String(128), nullable=False)
    department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    require_review: Mapped[bool] = mapped_column(Boolean, nullable=False)


@event.listens_for(Session, "before_flush")
def _enforce_policy_version_lifecycle_before_flush(
    session: Session,
    flush_context: Any,
    instances: Any,
) -> None:
    """Enforce PolicyVersionStatus transitions on every ORM flush."""
    for obj in session.new:
        if isinstance(obj, PolicyVersion):
            PolicyVersionStatus(obj.status)

    for obj in session.dirty:
        if not isinstance(obj, PolicyVersion):
            continue
        state = sa.inspect(obj)
        hist = state.attrs.status.history
        if not hist.has_changes():
            continue
        old_status = hist.deleted[0] if hist.deleted else None
        if old_status is not None and old_status != obj.status:
            validate_policy_lifecycle_transition(old_status, obj.status)


class GrievancePolicyState(Base):
    """Mutable effective runtime policy state per grievance (preserves 0003 immutable columns)."""

    __tablename__ = "grievance_policy_states"
    __table_args__ = (
        CheckConstraint("effective_sla_days > 0", name="ck_grievance_policy_states_sla_positive"),
    )

    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_grievance_policy_states_grievance",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )
    effective_policy_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "policy_versions.version_id",
            name="fk_grievance_policy_states_version",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    effective_policy_version_code: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_sla_due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    effective_requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False)
    effective_evidence_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    effective_escalation_hours: Mapped[str | None] = mapped_column(String(32), nullable=True)
    missing_required_fields_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    answers_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    reconciled_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
    )


class GrievancePolicyReconciliation(Base):
    """Append-only audit record of open grievance re-evaluation during policy activation."""

    __tablename__ = "grievance_policy_reconciliations"

    reconciliation_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_grievance_policy_reconciliations_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    policy_version_before: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version_after: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    new_department_id: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    new_sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    new_due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    missing_fields_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    reconciliation_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    activation_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        default=utc_now,
    )
