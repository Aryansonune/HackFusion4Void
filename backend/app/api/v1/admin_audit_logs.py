"""Admin-only audit-log query endpoints with identity masking and oracle protection."""

from datetime import datetime

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditOutcome,
    AuditResourceType,
    AuditRetentionClass,
)
from app.models.user import User, UserRole
from app.schemas.audit import (
    AuditLogListResponse,
    AuditLogResponse,
    to_audit_log_response,
)
from app.services.audit_service import get_audit_log_detail, list_audit_logs

router = APIRouter(prefix="/api/v1/admin/audit-logs", tags=["admin-audit-logs"])


@router.get("", response_model=AuditLogListResponse)
def list_admin_audit_logs_endpoint(
    action: AuditAction | None = Query(default=None),
    actor_type: AuditActorType | None = Query(default=None),
    actor_user_id: str | None = Query(default=None, max_length=64),
    resource_type: AuditResourceType | None = Query(default=None),
    resource_id: str | None = Query(default=None, max_length=64),
    outcome: AuditOutcome | None = Query(default=None),
    retention_class: AuditRetentionClass | None = Query(default=None),
    correlation_id: str | None = Query(default=None, max_length=64),
    from_at: datetime | None = Query(default=None),
    to_at: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """List immutable audit logs with pagination and identity-hiding protection (ADMIN only)."""
    items, total = list_audit_logs(
        db,
        action=action,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        retention_class=retention_class,
        correlation_id=correlation_id,
        from_at=from_at,
        to_at=to_at,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(
        items=[to_audit_log_response(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{audit_id}", response_model=AuditLogResponse)
def get_admin_audit_log_endpoint(
    audit_id: str = Path(..., min_length=1, max_length=64),
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AuditLogResponse:
    """Retrieve a single audit record with identity masking when applicable (ADMIN only)."""
    entry = get_audit_log_detail(db, audit_id=audit_id)
    return to_audit_log_response(entry)
