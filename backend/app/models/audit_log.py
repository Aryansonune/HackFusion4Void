"""Append-only ORM model and canonical enums for security and governance audit logs."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class AuditActorType(str, Enum):
    """Authorized actor classifications recorded in audit_logs."""

    CITIZEN = "CITIZEN"
    OFFICER = "OFFICER"
    ADMIN = "ADMIN"
    AI_SYSTEM = "AI_SYSTEM"
    ANONYMOUS = "ANONYMOUS"
    SYSTEM = "SYSTEM"


class AuditOutcome(str, Enum):
    """Canonical audit event outcomes."""

    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    DENIED = "DENIED"


class AuditResourceType(str, Enum):
    """Canonical resource domains tracked by audit_logs."""

    AUTH = "AUTH"
    USER = "USER"
    GRIEVANCE = "GRIEVANCE"
    ASSIGNMENT = "ASSIGNMENT"
    POLICY = "POLICY"
    WORKFLOW = "WORKFLOW"


class AuditRetentionClass(str, Enum):
    """Explicit operational retention classification for audit records."""

    STANDARD = "STANDARD"
    PROTECTED = "PROTECTED"


class AuditAgentName(str, Enum):
    """Fixed registry of approved LangGraph/workflow agent identifiers for AI_SYSTEM audits."""

    INTAKE_AGENT = "intake_agent"
    CLASSIFICATION_AGENT = "classification_agent"
    RAG_AGENT = "rag_agent"
    DUPLICATE_AGENT = "duplicate_agent"
    POLICY_AGENT = "policy_agent"
    PREDICTIVE_AGENT = "predictive_agent"
    ACTION_EXECUTOR_AGENT = "action_executor_agent"
    WORKFLOW_ORCHESTRATOR = "workflow_orchestrator"


class AuditAction(str, Enum):
    """Registered audit actions across Phase 3 operations and reserved Phase 4 AI nodes."""

    AUTH_CITIZEN_REGISTERED = "AUTH_CITIZEN_REGISTERED"
    AUTH_LOGIN = "AUTH_LOGIN"
    AUTH_PASSWORD_CHANGED = "AUTH_PASSWORD_CHANGED"
    AUTH_TOKEN_REJECTED = "AUTH_TOKEN_REJECTED"
    RBAC_ACCESS_DENIED = "RBAC_ACCESS_DENIED"
    ADMIN_BOOTSTRAP_CREATED = "ADMIN_BOOTSTRAP_CREATED"
    ADMIN_USER_CREATED = "ADMIN_USER_CREATED"
    ADMIN_USER_UPDATED = "ADMIN_USER_UPDATED"
    GRIEVANCE_SUBMITTED = "GRIEVANCE_SUBMITTED"
    GRIEVANCE_IDEMPOTENCY_CONFLICT = "GRIEVANCE_IDEMPOTENCY_CONFLICT"
    GRIEVANCE_ASSIGNED = "GRIEVANCE_ASSIGNED"
    GRIEVANCE_REASSIGNED = "GRIEVANCE_REASSIGNED"
    GRIEVANCE_ASSIGNMENT_REVOKED = "GRIEVANCE_ASSIGNMENT_REVOKED"
    GRIEVANCE_STATUS_TRANSITIONED = "GRIEVANCE_STATUS_TRANSITIONED"
    GRIEVANCE_RESOLUTION_CONFIRMED = "GRIEVANCE_RESOLUTION_CONFIRMED"
    GRIEVANCE_DISPUTED = "GRIEVANCE_DISPUTED"
    GRIEVANCE_ADJUDICATED = "GRIEVANCE_ADJUDICATED"
    PROTECTED_GRIEVANCE_ACCESSED = "PROTECTED_GRIEVANCE_ACCESSED"
    AI_INTAKE_STRUCTURED = "AI_INTAKE_STRUCTURED"
    AI_POLICY_EVALUATED = "AI_POLICY_EVALUATED"
    AI_RAG_RETRIEVED = "AI_RAG_RETRIEVED"
    AI_DUPLICATE_LINKED = "AI_DUPLICATE_LINKED"
    AI_ASSIGNMENT_RECOMMENDED = "AI_ASSIGNMENT_RECOMMENDED"
    AI_ACTION_BLOCKED = "AI_ACTION_BLOCKED"
    POLICY_VERSION_ACTIVATED = "POLICY_VERSION_ACTIVATED"
    POLICY_ACTIVATION_FAILED = "POLICY_ACTIVATION_FAILED"
    CITIZEN_FOLLOWUP_SUBMITTED = "CITIZEN_FOLLOWUP_SUBMITTED"


class AuditLog(Base):
    """Strictly append-only security, governance, and AI-action audit record."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN', 'AI_SYSTEM', 'ANONYMOUS', 'SYSTEM')",
            name="valid_audit_actor_type",
        ),
        CheckConstraint(
            "(actor_type IN ('CITIZEN', 'OFFICER', 'ADMIN') AND actor_user_id IS NOT NULL) "
            "OR (actor_type IN ('AI_SYSTEM', 'ANONYMOUS', 'SYSTEM') AND actor_user_id IS NULL)",
            name="audit_actor_user_consistency",
        ),
        CheckConstraint(
            "resource_type IN ('AUTH', 'USER', 'GRIEVANCE', 'ASSIGNMENT', 'POLICY', 'WORKFLOW')",
            name="valid_audit_resource_type",
        ),
        CheckConstraint(
            "outcome IN ('SUCCESS', 'FAILURE', 'DENIED')",
            name="valid_audit_outcome",
        ),
        CheckConstraint(
            "retention_class IN ('STANDARD', 'PROTECTED')",
            name="valid_audit_retention_class",
        ),
        CheckConstraint(
            "(is_identity_protected IS FALSE) OR (retention_class = 'PROTECTED')",
            name="identity_protected_requires_protected_retention",
        ),
        CheckConstraint(
            "(actor_type = 'AI_SYSTEM') OR (agent_name IS NULL AND model_name IS NULL)",
            name="ai_metadata_only_for_ai_system",
        ),
        CheckConstraint(
            "length(trim(action)) > 0",
            name="non_blank_audit_action",
        ),
        CheckConstraint(
            "length(trim(summary)) > 0",
            name="non_blank_audit_summary",
        ),
        Index("ix_audit_logs_created_at_audit_id", "created_at", "audit_id"),
        Index("ix_audit_logs_retention_created", "retention_class", "created_at"),
        Index("ix_audit_logs_resource", "resource_type", "resource_id"),
    )

    audit_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_audit_logs_actor_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    retention_class: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=sa.text("'STANDARD'"),
        default=AuditRetentionClass.STANDARD.value,
    )
    is_identity_protected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=sa.false(),
        default=False,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
    )
    correlation_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    agent_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        index=True,
    )
