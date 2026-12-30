"""Audit log construction, retention classification, transaction-safe writers, and queries."""

from datetime import datetime, timezone
import logging
import sys
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.correlation import get_correlation_id
from app.db.session import sqlite_write_ctx
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditLog,
    AuditOutcome,
    AuditResourceType,
    AuditRetentionClass,
)
from app.schemas.audit import (
    AuditMetadataBase,
    build_audit_summary,
    validate_approved_agent_name,
    validate_approved_model_name,
    validate_audit_metadata,
)

logger = logging.getLogger(__name__)

_STANDARD_NON_GRIEVANCE_ACTIONS = {
    AuditAction.AUTH_LOGIN.value,
    AuditAction.AUTH_CITIZEN_REGISTERED.value,
    AuditAction.AUTH_TOKEN_REJECTED.value,
    AuditAction.GRIEVANCE_IDEMPOTENCY_CONFLICT.value,
}

_PROTECTED_NON_GRIEVANCE_ACTIONS = {
    AuditAction.AUTH_PASSWORD_CHANGED.value,
    AuditAction.RBAC_ACCESS_DENIED.value,
    AuditAction.ADMIN_BOOTSTRAP_CREATED.value,
    AuditAction.ADMIN_USER_CREATED.value,
    AuditAction.POLICY_VERSION_ACTIVATED.value,
    AuditAction.POLICY_ACTIVATION_FAILED.value,
}

_ALWAYS_PROTECTED_GRIEVANCE_ACTIONS = {
    AuditAction.GRIEVANCE_DISPUTED.value,
    AuditAction.GRIEVANCE_ASSIGNMENT_REVOKED.value,
    AuditAction.PROTECTED_GRIEVANCE_ACCESSED.value,
    AuditAction.AI_ACTION_BLOCKED.value,
}


def resolve_retention_class(
    *,
    action: AuditAction | str,
    policy_sensitive: bool | None = None,
    policy_identity_hiding: bool | None = None,
    has_grievance: bool = False,
    metadata: AuditMetadataBase | dict[str, Any] | None = None,
) -> AuditRetentionClass:
    """Apply the closed deterministic retention classification decision table."""
    action_val = action.value if isinstance(action, AuditAction) else str(action)
    if action_val in _STANDARD_NON_GRIEVANCE_ACTIONS:
        return AuditRetentionClass.STANDARD
    if action_val in _PROTECTED_NON_GRIEVANCE_ACTIONS:
        return AuditRetentionClass.PROTECTED

    if action_val == AuditAction.ADMIN_USER_UPDATED.value:
        meta_dict = (
            metadata.model_dump(mode="json")
            if isinstance(metadata, AuditMetadataBase)
            else (metadata or {})
        )
        security_changed = bool(meta_dict.get("security_state_changed"))
        revoked_count = int(meta_dict.get("revoked_assignment_count") or 0)
        outcome_reason = meta_dict.get("outcome_reason")
        if (
            security_changed
            or revoked_count > 0
            or outcome_reason
            in {
                "updated_with_revocation",
                "promotion_blocked",
                "self_lockout_blocked",
                "last_admin_blocked",
            }
        ):
            return AuditRetentionClass.PROTECTED
        return AuditRetentionClass.STANDARD

    if action_val in _ALWAYS_PROTECTED_GRIEVANCE_ACTIONS:
        return AuditRetentionClass.PROTECTED

    if action_val == AuditAction.GRIEVANCE_ADJUDICATED.value:
        return (
            AuditRetentionClass.PROTECTED
            if has_grievance
            else AuditRetentionClass.STANDARD
        )

    if policy_sensitive or policy_identity_hiding:
        return AuditRetentionClass.PROTECTED

    return AuditRetentionClass.STANDARD


def resolve_identity_protection(
    *,
    actor_type: AuditActorType,
    policy_identity_hiding: bool | None,
) -> bool:
    """Return True only when exposing actor_user_id would unmask an identity-hiding citizen."""
    return bool(policy_identity_hiding) and actor_type == AuditActorType.CITIZEN


def build_audit_log_entry(
    *,
    action: AuditAction | str,
    actor_type: AuditActorType,
    actor_user_id: str | None,
    resource_type: AuditResourceType,
    resource_id: str | None,
    outcome: AuditOutcome,
    metadata: AuditMetadataBase | dict[str, Any],
    policy_sensitive: bool | None = None,
    policy_identity_hiding: bool | None = None,
    has_grievance: bool = False,
    correlation_id: str | None = None,
    agent_name: str | None = None,
    model_name: str | None = None,
    created_at: datetime | None = None,
) -> AuditLog:
    """Validate registries, metadata allowlists, summary templates, and retention rules."""
    if actor_type in (AuditActorType.CITIZEN, AuditActorType.OFFICER, AuditActorType.ADMIN):
        if not actor_user_id or not actor_user_id.strip():
            raise ValueError(f"actor_user_id is required for actor_type '{actor_type.value}'.")
    elif actor_user_id is not None:
        raise ValueError(f"actor_user_id must be None for actor_type '{actor_type.value}'.")

    if actor_type == AuditActorType.AI_SYSTEM:
        if agent_name is None or model_name is None:
            raise ValueError("AI_SYSTEM audit entries require approved agent_name and model_name.")
        validated_agent = validate_approved_agent_name(agent_name)
        validated_model = validate_approved_model_name(model_name)
    else:
        if agent_name is not None or model_name is not None:
            raise ValueError("agent_name and model_name may only be set for AI_SYSTEM actors.")
        validated_agent = None
        validated_model = None

    validated_meta, serialized_meta = validate_audit_metadata(action, metadata)
    rendered_summary = build_audit_summary(action, outcome, validated_meta)
    is_identity_protected = resolve_identity_protection(
        actor_type=actor_type,
        policy_identity_hiding=policy_identity_hiding,
    )
    retention_class = resolve_retention_class(
        action=action,
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        has_grievance=has_grievance,
        metadata=validated_meta,
    )
    if is_identity_protected and retention_class != AuditRetentionClass.PROTECTED:
        retention_class = AuditRetentionClass.PROTECTED

    resolved_correlation_id = (
        correlation_id if correlation_id is not None else get_correlation_id()
    )

    action_val = action.value if isinstance(action, AuditAction) else str(action)

    return AuditLog(
        actor_type=actor_type.value,
        actor_user_id=actor_user_id,
        action=action_val,
        resource_type=resource_type.value,
        resource_id=resource_id,
        outcome=outcome.value,
        retention_class=retention_class.value,
        is_identity_protected=is_identity_protected,
        summary=rendered_summary,
        metadata_json=serialized_meta,
        correlation_id=resolved_correlation_id,
        agent_name=validated_agent,
        model_name=validated_model,
        created_at=created_at or utc_now(),
    )


def add_success_audit(
    db: Session,
    *,
    action: AuditAction | str,
    actor_type: AuditActorType,
    actor_user_id: str | None,
    resource_type: AuditResourceType,
    resource_id: str | None,
    metadata: AuditMetadataBase | dict[str, Any],
    policy_sensitive: bool | None = None,
    policy_identity_hiding: bool | None = None,
    has_grievance: bool = False,
    correlation_id: str | None = None,
    agent_name: str | None = None,
    model_name: str | None = None,
    created_at: datetime | None = None,
) -> AuditLog:
    """Attach a validated SUCCESS AuditLog inside the caller's open business transaction."""
    entry = build_audit_log_entry(
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.SUCCESS,
        metadata=metadata,
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=correlation_id,
        agent_name=agent_name,
        model_name=model_name,
        created_at=created_at,
    )
    db.add(entry)
    return entry


def _persist_isolated_failure_audit(
    db: Session,
    *,
    action: AuditAction | str,
    actor_type: AuditActorType,
    actor_user_id: str | None,
    resource_type: AuditResourceType,
    resource_id: str | None,
    outcome: AuditOutcome,
    metadata: AuditMetadataBase | dict[str, Any],
    policy_sensitive: bool | None = None,
    policy_identity_hiding: bool | None = None,
    has_grievance: bool = False,
    correlation_id: str | None = None,
    agent_name: str | None = None,
    model_name: str | None = None,
    raise_on_persist_error: bool = False,
) -> None:
    """Commit only a FAILURE/DENIED audit record after rolling back any dirty/read state."""
    if outcome == AuditOutcome.SUCCESS:
        raise ValueError("Isolated failure audit helper must not record SUCCESS outcomes.")

    # Always discard any open read snapshot or aborted work before inserting an isolated audit row.
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        db.rollback()
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("Audit session retained dirty business state after rollback.")

    entry = build_audit_log_entry(
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        metadata=metadata,
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=correlation_id,
        agent_name=agent_name,
        model_name=model_name,
    )
    try:
        with sqlite_write_ctx(db):
            db.add(entry)
            db.commit()
    except Exception as exc:  # pragma: no cover - defensive preservation of primary 401/403/409/429
        try:
            db.rollback()
        except Exception:
            pass
        action_label = action.value if isinstance(action, AuditAction) else str(action)
        print(
            f"[audit-warning] failed to persist {action_label} ({outcome.value}): {type(exc).__name__}",
            file=sys.stderr,
        )
        if raise_on_persist_error:
            raise


def record_security_audit_event(
    db: Session,
    *,
    action: AuditAction,
    actor_type: AuditActorType,
    actor_user_id: str | None,
    resource_type: AuditResourceType,
    resource_id: str | None,
    outcome: AuditOutcome,
    metadata: AuditMetadataBase | dict[str, Any],
    correlation_id: str | None = None,
) -> None:
    """Persist an isolated pre-mutation security denial (401/403/429) safely."""
    _persist_isolated_failure_audit(
        db,
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        metadata=metadata,
        correlation_id=correlation_id,
    )


def record_business_failure_audit(
    db: Session,
    *,
    action: AuditAction | str,
    actor_type: AuditActorType,
    actor_user_id: str | None,
    resource_type: AuditResourceType,
    resource_id: str | None,
    outcome: AuditOutcome,
    metadata: AuditMetadataBase | dict[str, Any],
    policy_sensitive: bool | None = None,
    policy_identity_hiding: bool | None = None,
    has_grievance: bool = False,
    correlation_id: str | None = None,
    agent_name: str | None = None,
    model_name: str | None = None,
    raise_on_persist_error: bool = False,
) -> None:
    """Persist an isolated business-operation failure AFTER rolling back and exiting service locks."""
    _persist_isolated_failure_audit(
        db,
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        metadata=metadata,
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=correlation_id,
        agent_name=agent_name,
        model_name=model_name,
        raise_on_persist_error=raise_on_persist_error,
    )


def _normalize_utc_filter(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must include a timezone offset.",
        )
    return value.astimezone(timezone.utc)


def _clean_optional_filter(value: str | None, field_name: str, *, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must not be blank.",
        )
    if len(cleaned) > max_len:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must not exceed {max_len} characters.",
        )
    return cleaned


def list_audit_logs(
    db: Session,
    *,
    action: AuditAction | None = None,
    actor_type: AuditActorType | None = None,
    actor_user_id: str | None = None,
    resource_type: AuditResourceType | None = None,
    resource_id: str | None = None,
    outcome: AuditOutcome | None = None,
    retention_class: AuditRetentionClass | None = None,
    correlation_id: str | None = None,
    from_at: datetime | None = None,
    to_at: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    """Query audit logs with deterministic ordering and identity-hiding oracle protection."""
    norm_from = _normalize_utc_filter(from_at, "from_at")
    norm_to = _normalize_utc_filter(to_at, "to_at")
    if norm_from is not None and norm_to is not None and norm_from > norm_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="from_at must be earlier than or equal to to_at.",
        )

    filters = []
    if action is not None:
        filters.append(AuditLog.action == action.value)
    if actor_type is not None:
        filters.append(AuditLog.actor_type == actor_type.value)

    cleaned_actor_id = _clean_optional_filter(actor_user_id, "actor_user_id", max_len=36)
    if cleaned_actor_id is not None:
        # Exclude identity-protected citizen events from actor_user_id filter matches
        # so Admin cannot use query filtering as an unmasking oracle.
        filters.append(AuditLog.actor_user_id == cleaned_actor_id)
        filters.append(AuditLog.is_identity_protected.is_(False))

    if resource_type is not None:
        filters.append(AuditLog.resource_type == resource_type.value)

    cleaned_resource_id = _clean_optional_filter(resource_id, "resource_id", max_len=64)
    if cleaned_resource_id is not None:
        filters.append(AuditLog.resource_id == cleaned_resource_id)

    if outcome is not None:
        filters.append(AuditLog.outcome == outcome.value)
    if retention_class is not None:
        filters.append(AuditLog.retention_class == retention_class.value)

    cleaned_corr_id = _clean_optional_filter(correlation_id, "correlation_id", max_len=64)
    if cleaned_corr_id is not None:
        filters.append(AuditLog.correlation_id == cleaned_corr_id)

    if norm_from is not None:
        filters.append(AuditLog.created_at >= norm_from)
    if norm_to is not None:
        filters.append(AuditLog.created_at <= norm_to)

    total = int(db.scalar(select(func.count(AuditLog.audit_id)).where(*filters)) or 0)
    items = list(
        db.scalars(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.audit_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return items, total


def get_audit_log_detail(db: Session, *, audit_id: str) -> AuditLog:
    """Fetch one AuditLog row by ID after trimming/validating audit_id bounds."""
    cleaned_id = _clean_optional_filter(audit_id, "audit_id", max_len=36)
    assert cleaned_id is not None
    entry = db.get(AuditLog, cleaned_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audit log entry not found.",
        )
    return entry
