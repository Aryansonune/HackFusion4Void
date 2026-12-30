"""Atomic, concurrency-safe, idempotent policy snapshot import service (Extension 1 Phase 2)."""

import hashlib

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import sqlite_write_ctx
from app.db.types import utc_now
from app.models.policy_version import (
    PolicyCategory,
    PolicyDepartment,
    PolicyField,
    PolicyLocalRule,
    PolicyVersion,
    PolicyVersionStatus,
)
from app.schemas.policy import (
    PolicyImportResponse,
    PolicyImportSummaryCounts,
    PolicyVersionListResponse,
    PolicyVersionSummaryItem,
)
from app.services.policy_csv_parser import normalize_version_code
from app.services.policy_validator import validate_policy_snapshot_bytes


def _compute_snapshot_hash(
    *,
    version_code: str,
    department_directory_bytes: bytes,
    fields_bytes: bytes,
    category_master_bytes: bytes,
    local_rules_bytes: bytes,
) -> str:
    h = hashlib.sha256()
    h.update(version_code.encode("utf-8"))
    for chunk in (
        department_directory_bytes,
        fields_bytes,
        category_master_bytes,
        local_rules_bytes,
    ):
        h.update(len(chunk).to_bytes(8, "big"))
        h.update(chunk)
    return h.hexdigest()


def _counts_for_version(db: Session, version_id: str) -> PolicyImportSummaryCounts:
    return PolicyImportSummaryCounts(
        departments=int(
            db.scalar(
                select(func.count())
                .select_from(PolicyDepartment)
                .where(PolicyDepartment.policy_version_id == version_id)
            )
            or 0
        ),
        fields=int(
            db.scalar(
                select(func.count())
                .select_from(PolicyField)
                .where(PolicyField.policy_version_id == version_id)
            )
            or 0
        ),
        categories=int(
            db.scalar(
                select(func.count())
                .select_from(PolicyCategory)
                .where(PolicyCategory.policy_version_id == version_id)
            )
            or 0
        ),
        local_rules=int(
            db.scalar(
                select(func.count())
                .select_from(PolicyLocalRule)
                .where(PolicyLocalRule.policy_version_id == version_id)
            )
            or 0
        ),
    )


def _check_existing_idempotency(
    db: Session,
    *,
    normalized_code: str,
    cleaned_req_id: str | None,
    content_hash: str,
    active_code: str | None,
) -> tuple[PolicyImportResponse | None, PolicyVersion | None]:
    """Check idempotency/conflict against persisted versions inside a locked transaction."""
    if cleaned_req_id:
        by_req = db.scalar(
            select(PolicyVersion).where(PolicyVersion.import_request_id == cleaned_req_id)
        )
        if by_req is not None:
            if by_req.content_hash == content_hash and by_req.version_code == normalized_code:
                return (
                    PolicyImportResponse(
                        version_id=by_req.version_id,
                        version_code=by_req.version_code,
                        status="VALIDATED",
                        import_request_id=by_req.import_request_id,
                        content_hash=by_req.content_hash,
                        idempotent_replay=True,
                        counts=_counts_for_version(db, by_req.version_id),
                        errors=[],
                        active_version_code=active_code,
                    ),
                    by_req,
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="import_request_id already used for a different policy snapshot.",
            )

    existing_ver = db.scalar(
        select(PolicyVersion).where(PolicyVersion.version_code == normalized_code)
    )
    if existing_ver is not None and existing_ver.status in {
        PolicyVersionStatus.VALIDATED.value,
        PolicyVersionStatus.ACTIVE.value,
        PolicyVersionStatus.SUPERSEDED.value,
    }:
        if existing_ver.content_hash == content_hash:
            return (
                PolicyImportResponse(
                    version_id=existing_ver.version_id,
                    version_code=existing_ver.version_code,
                    status="VALIDATED",
                    import_request_id=existing_ver.import_request_id,
                    content_hash=existing_ver.content_hash,
                    idempotent_replay=True,
                    counts=_counts_for_version(db, existing_ver.version_id),
                    errors=[],
                    active_version_code=active_code,
                ),
                existing_ver,
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Policy version '{normalized_code}' already exists in state "
                f"'{existing_ver.status}' with different content."
            ),
        )
    return None, existing_ver


def list_policy_versions(db: Session) -> PolicyVersionListResponse:
    """List all persisted policy versions ordered by creation time."""
    versions = db.scalars(
        select(PolicyVersion).order_by(PolicyVersion.created_at.asc(), PolicyVersion.version_code.asc())
    ).all()
    active = next(
        (v.version_code for v in versions if v.status == PolicyVersionStatus.ACTIVE.value),
        None,
    )
    items = [
        PolicyVersionSummaryItem(
            version_id=v.version_id,
            version_code=v.version_code,
            policy_scope=v.policy_scope,
            status=v.status,
            import_request_id=v.import_request_id,
            content_hash=v.content_hash,
            created_at=v.created_at,
            validated_at=v.validated_at,
            activated_at=v.activated_at,
            superseded_at=v.superseded_at,
            counts=_counts_for_version(db, v.version_id),
        )
        for v in versions
    ]
    return PolicyVersionListResponse(active_version_code=active, items=items)


def import_policy_snapshot(
    db: Session,
    *,
    version_code: str,
    department_directory_bytes: bytes,
    fields_bytes: bytes,
    category_master_bytes: bytes,
    local_rules_bytes: bytes,
    initiating_admin_id: str | None = None,
    import_request_id: str | None = None,
) -> PolicyImportResponse:
    """Parse, strictly validate, and atomically persist a non-active policy snapshot."""
    try:
        normalized_code = normalize_version_code(version_code)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    cleaned_req_id = import_request_id.strip() if import_request_id else None
    content_hash = _compute_snapshot_hash(
        version_code=normalized_code,
        department_directory_bytes=department_directory_bytes,
        fields_bytes=fields_bytes,
        category_master_bytes=category_master_bytes,
        local_rules_bytes=local_rules_bytes,
    )

    # Pure CPU validation before acquiring any DB write lock
    snapshot, errors = validate_policy_snapshot_bytes(
        version_code=normalized_code,
        department_directory_bytes=department_directory_bytes,
        fields_bytes=fields_bytes,
        category_master_bytes=category_master_bytes,
        local_rules_bytes=local_rules_bytes,
    )

    with sqlite_write_ctx(db):
        # Row-level lock on the GLOBAL ACTIVE version serializes concurrent imports in PostgreSQL
        # without modifying the ACTIVE row itself.
        active_row = db.scalar(
            select(PolicyVersion)
            .where(
                PolicyVersion.policy_scope == "GLOBAL",
                PolicyVersion.status == PolicyVersionStatus.ACTIVE.value,
            )
            .with_for_update()
        )
        active_code = active_row.version_code if active_row is not None else None

        replay, existing_ver = _check_existing_idempotency(
            db,
            normalized_code=normalized_code,
            cleaned_req_id=cleaned_req_id,
            content_hash=content_hash,
            active_code=active_code,
        )
        if replay is not None:
            return replay

        if snapshot is None or errors:
            return PolicyImportResponse(
                version_id=None,
                version_code=normalized_code,
                status="REJECTED",
                import_request_id=cleaned_req_id,
                content_hash=content_hash,
                idempotent_replay=False,
                counts=PolicyImportSummaryCounts(),
                errors=errors,
                active_version_code=active_code,
            )

        try:
            if existing_ver is not None and existing_ver.status in {
                PolicyVersionStatus.IMPORTED.value,
                PolicyVersionStatus.REJECTED.value,
            }:
                db.delete(existing_ver)
                db.flush()

            ver = PolicyVersion(
                version_code=normalized_code,
                policy_scope="GLOBAL",
                status=PolicyVersionStatus.IMPORTED.value,
                import_request_id=cleaned_req_id,
                content_hash=content_hash,
                initiating_admin_id=initiating_admin_id,
            )
            db.add(ver)
            db.flush()

            for d in snapshot.departments:
                db.add(
                    PolicyDepartment(
                        policy_version_id=ver.version_id,
                        department_id=d.department_id,
                        department_name=d.department_name,
                        service_scope=d.service_scope,
                        jurisdiction_type=d.jurisdiction_type,
                        jurisdiction_mapping=d.jurisdiction_mapping,
                        contact_email_demo=d.contact_email_demo,
                        contact_channel=d.contact_channel,
                        mock_webhook_id=d.mock_webhook_id,
                        is_real_contact=d.is_real_contact,
                        notes=d.notes,
                    )
                )
            for f in snapshot.fields:
                db.add(
                    PolicyField(
                        policy_version_id=ver.version_id,
                        field_id=f.field_id,
                        prompt=f.prompt,
                        field_type=f.field_type,
                        constraint_expr=f.constraint_expr,
                    )
                )
            db.flush()

            for c in snapshot.categories:
                db.add(
                    PolicyCategory(
                        policy_version_id=ver.version_id,
                        category_id=c.category_id,
                        category=c.category,
                        subcategory=c.subcategory,
                        responsible_department_id=c.responsible_department_id,
                        responsible_department=c.responsible_department,
                        default_assignee=c.default_assignee,
                        sla_days=c.sla_days,
                        sensitive=c.sensitive,
                        identity_hiding=c.identity_hiding,
                        default_priority=c.default_priority,
                        auto_resolution_allowed=c.auto_resolution_allowed,
                        policy_note=c.policy_note,
                        required_fields=c.required_fields,
                        evidence_mode=c.evidence_mode,
                        escalation_hours=c.escalation_hours,
                    )
                )
            db.flush()

            for lr in snapshot.local_rules:
                db.add(
                    PolicyLocalRule(
                        policy_version_id=ver.version_id,
                        category_id=lr.category_id,
                        taluka=lr.taluka,
                        department_id=lr.department_id,
                        sla_days=lr.sla_days,
                        require_review=lr.require_review,
                    )
                )

            ver.status = PolicyVersionStatus.VALIDATED.value
            ver.validated_at = utc_now()
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            replay_after_race, _ = _check_existing_idempotency(
                db,
                normalized_code=normalized_code,
                cleaned_req_id=cleaned_req_id,
                content_hash=content_hash,
                active_code=active_code,
            )
            if replay_after_race is not None:
                return replay_after_race
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Concurrent policy import conflict for version '{normalized_code}'.",
            ) from exc

    return PolicyImportResponse(
        version_id=ver.version_id,
        version_code=ver.version_code,
        status="VALIDATED",
        import_request_id=ver.import_request_id,
        content_hash=ver.content_hash,
        idempotent_replay=False,
        counts=PolicyImportSummaryCounts(
            departments=len(snapshot.departments),
            fields=len(snapshot.fields),
            categories=len(snapshot.categories),
            local_rules=len(snapshot.local_rules),
        ),
        errors=[],
        active_version_code=active_code,
    )
