"""Transactional, concurrency-safe runtime policy activation and open grievance reconciliation."""

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import sqlite_write_ctx
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditResourceType,
)
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance, GrievanceStatus
from app.models.category_master import GrievanceCategoryMaster
from app.models.policy_version import (
    GrievancePolicyReconciliation,
    GrievancePolicyState,
    PolicyCategory,
    PolicyDepartment,
    PolicyVersion,
    PolicyVersionStatus,
)
from app.schemas.audit import AuditMetadataBase, register_audit_event_schema
from app.schemas.policy import PolicyActivationResponse
from app.services.active_policy_resolver import (
    PolicyCategoryResolutionError,
    resolve_effective_policy_for_category,
)
from app.services.audit_service import add_success_audit
from app.services.policy_csv_parser import normalize_version_code, version_number


class PolicyActivationAuditMetadata(AuditMetadataBase):
    """Allowlisted metadata for runtime policy activation audit events."""

    previous_version: str
    new_version: str
    reconciled_open_grievances: int = 0
    outcome_reason: str


def _build_policy_activation_summary(meta: AuditMetadataBase, outcome) -> str:
    assert isinstance(meta, PolicyActivationAuditMetadata)
    return (
        f"Runtime policy activation {outcome.value.lower()} "
        f"({meta.previous_version}->{meta.new_version}, "
        f"reconciled={meta.reconciled_open_grievances}, reason={meta.outcome_reason})."
    )


register_audit_event_schema(
    AuditAction.POLICY_VERSION_ACTIVATED.value,
    PolicyActivationAuditMetadata,
    summary_builder=_build_policy_activation_summary,
)
register_audit_event_schema(
    AuditAction.POLICY_ACTIVATION_FAILED.value,
    PolicyActivationAuditMetadata,
    summary_builder=_build_policy_activation_summary,
)

OPEN_RECONCILABLE_STATUSES: frozenset[str] = frozenset(
    {
        GrievanceStatus.SUBMITTED.value,
        GrievanceStatus.UNDER_HUMAN_REVIEW.value,
        GrievanceStatus.ASSIGNED.value,
        GrievanceStatus.IN_PROGRESS.value,
        GrievanceStatus.DISPUTED.value,
        GrievanceStatus.REOPENED.value,
    }
)


def _sync_new_departments_to_directory(db: Session, target_version: PolicyVersion) -> None:
    """Ensure newly introduced specialist departments and categories exist in master tables."""
    existing_dept_ids = set(db.scalars(select(DepartmentDirectory.department_id)).all())
    policy_depts = db.scalars(
        select(PolicyDepartment).where(PolicyDepartment.policy_version_id == target_version.version_id)
    ).all()
    for pd in policy_depts:
        if pd.department_id not in existing_dept_ids:
            db.add(
                DepartmentDirectory(
                    department_id=pd.department_id,
                    department_name=pd.department_name,
                    service_scope=pd.service_scope,
                    jurisdiction_type=pd.jurisdiction_type,
                    jurisdiction_mapping=pd.jurisdiction_mapping,
                    contact_email_demo=pd.contact_email_demo,
                    contact_channel=pd.contact_channel,
                    mock_webhook_id=pd.mock_webhook_id,
                    is_real_contact=pd.is_real_contact,
                    notes=pd.notes,
                )
            )
    db.flush()

    existing_cat_ids = set(db.scalars(select(GrievanceCategoryMaster.category_id)).all())
    policy_cats = db.scalars(
        select(PolicyCategory).where(PolicyCategory.policy_version_id == target_version.version_id)
    ).all()
    for pc in policy_cats:
        if pc.category_id not in existing_cat_ids:
            db.add(
                GrievanceCategoryMaster(
                    category_id=pc.category_id,
                    category=pc.category,
                    subcategory=pc.subcategory,
                    responsible_department_id=pc.responsible_department_id,
                    responsible_department=pc.responsible_department,
                    default_assignee=pc.default_assignee,
                    sla_days=pc.sla_days,
                    sensitive=pc.sensitive,
                    identity_hiding=pc.identity_hiding,
                    default_priority=pc.default_priority,
                    auto_resolution_allowed=pc.auto_resolution_allowed,
                    policy_note=pc.policy_note,
                )
            )
    db.flush()


def _reconcile_open_grievances(
    db: Session,
    *,
    previous_version_code: str,
    target_version: PolicyVersion,
    actor_user_id: str | None,
    activation_request_id: str | None,
    now,
) -> tuple[int, int]:
    """Re-evaluate all OPEN grievances under target_version from their original created_at."""
    open_grievances = list(
        db.scalars(
            select(Grievance)
            .where(Grievance.status.in_(sorted(OPEN_RECONCILABLE_STATUSES)))
            .order_by(Grievance.created_at.asc(), Grievance.grievance_id.asc())
        ).all()
    )

    reconciled_count = 0
    missing_info_count = 0

    for g in open_grievances:
        state = db.get(GrievancePolicyState, g.grievance_id)
        if state is not None and state.effective_policy_version_id == target_version.version_id:
            continue

        try:
            eff = resolve_effective_policy_for_category(
                db,
                category_id=g.category_id,
                taluka=g.broad_location_taluka,
                version=target_version,
            )
        except PolicyCategoryResolutionError:
            continue

        prev_ver = state.effective_policy_version_code if state else previous_version_code
        prev_dept = state.effective_department_id if state else g.department_id
        prev_sla_days = state.effective_sla_days if state else int(g.policy_sla_days)
        prev_due_at = state.effective_sla_due_at if state else g.sla_due_at
        existing_answers = dict(state.answers_json) if state and state.answers_json else {}

        # Official formula: original submission date + effective SLA in calendar days
        new_due_at = g.created_at + timedelta(days=eff.sla_days)
        missing_fields = [f for f in eff.required_fields if f not in existing_answers]
        if missing_fields:
            missing_info_count += 1

        # Update mutable effective department on grievance (0003 immutable columns untouched)
        g.department_id = eff.department_id

        if state is None:
            state = GrievancePolicyState(
                grievance_id=g.grievance_id,
                effective_policy_version_id=target_version.version_id,
                effective_policy_version_code=target_version.version_code,
                effective_department_id=eff.department_id,
                effective_sla_days=eff.sla_days,
                effective_sla_due_at=new_due_at,
                effective_requires_human_review=eff.requires_human_review,
                effective_evidence_mode=eff.evidence_mode,
                effective_escalation_hours=eff.escalation_hours,
                missing_required_fields_json=missing_fields,
                answers_json=existing_answers,
                reconciled_at=now,
                updated_at=now,
            )
            db.add(state)
        else:
            state.effective_policy_version_id = target_version.version_id
            state.effective_policy_version_code = target_version.version_code
            state.effective_department_id = eff.department_id
            state.effective_sla_days = eff.sla_days
            state.effective_sla_due_at = new_due_at
            state.effective_requires_human_review = eff.requires_human_review
            state.effective_evidence_mode = eff.evidence_mode
            state.effective_escalation_hours = eff.escalation_hours
            state.missing_required_fields_json = missing_fields
            state.reconciled_at = now
            state.updated_at = now

        db.add(
            GrievancePolicyReconciliation(
                grievance_id=g.grievance_id,
                policy_version_before=prev_ver,
                policy_version_after=target_version.version_code,
                previous_department_id=prev_dept,
                new_department_id=eff.department_id,
                previous_sla_days=prev_sla_days,
                new_sla_days=eff.sla_days,
                previous_due_at=prev_due_at,
                new_due_at=new_due_at,
                missing_fields_json=missing_fields,
                reconciliation_reason=(
                    f"Runtime policy activation {prev_ver} -> {target_version.version_code}"
                ),
                activation_request_id=activation_request_id,
                actor_user_id=actor_user_id,
            )
        )
        reconciled_count += 1

    return reconciled_count, missing_info_count


def activate_policy_version(
    db: Session,
    *,
    version_code: str,
    admin_user_id: str,
    activation_request_id: str | None = None,
) -> PolicyActivationResponse:
    """Atomically activate a VALIDATED policy version and reconcile open grievances."""
    try:
        normalized_code = normalize_version_code(version_code)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    cleaned_req_id = activation_request_id.strip() if activation_request_id else None

    with sqlite_write_ctx(db):
        active_row = db.scalar(
            select(PolicyVersion)
            .where(
                PolicyVersion.policy_scope == "GLOBAL",
                PolicyVersion.status == PolicyVersionStatus.ACTIVE.value,
            )
            .with_for_update()
        )
        if active_row is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active baseline policy exists in GLOBAL scope.",
            )

        target = db.scalar(
            select(PolicyVersion)
            .where(PolicyVersion.version_code == normalized_code)
            .with_for_update()
        )
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Policy version '{normalized_code}' not found.",
            )

        # Idempotent replay if already ACTIVE
        if target.status == PolicyVersionStatus.ACTIVE.value:
            prev_code = None
            if target.previous_active_version_id:
                prev = db.get(PolicyVersion, target.previous_active_version_id)
                prev_code = prev.version_code if prev else None
            stored = target.activation_result_json or {}
            return PolicyActivationResponse(
                version_id=target.version_id,
                version_code=target.version_code,
                previous_active_version_code=prev_code,
                status=target.status,
                activated_at=target.activated_at,
                reconciled_open_grievances=int(stored.get("reconciled_open_grievances", 0)),
                grievances_missing_fields=int(stored.get("grievances_missing_fields", 0)),
                idempotent_replay=True,
                activation_request_id=cleaned_req_id,
            )

        if target.status == PolicyVersionStatus.SUPERSEDED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Policy version '{normalized_code}' is SUPERSEDED and cannot be reactivated.",
            )

        if target.status != PolicyVersionStatus.VALIDATED.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Policy version '{normalized_code}' must be VALIDATED before activation (current: {target.status}).",
            )

        # Enforce ordered activation: V1 -> V2 -> V3 -> V4
        active_num = version_number(active_row.version_code)
        target_num = version_number(target.version_code)
        if target_num != active_num + 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Out-of-order policy activation rejected: active is {active_row.version_code}, "
                    f"expected V{active_num + 1} before {target.version_code}."
                ),
            )

        now = utc_now()
        prev_code = active_row.version_code
        active_row.status = PolicyVersionStatus.SUPERSEDED.value
        active_row.superseded_at = now
        db.flush()

        target.previous_active_version_id = active_row.version_id
        target.status = PolicyVersionStatus.ACTIVE.value
        target.activated_at = now

        _sync_new_departments_to_directory(db, target)

        reconciled_count, missing_count = _reconcile_open_grievances(
            db,
            previous_version_code=prev_code,
            target_version=target,
            actor_user_id=admin_user_id,
            activation_request_id=cleaned_req_id,
            now=now,
        )

        target.activation_result_json = {
            "previous_active_version_code": prev_code,
            "reconciled_open_grievances": reconciled_count,
            "grievances_missing_fields": missing_count,
            "activation_request_id": cleaned_req_id,
        }

        add_success_audit(
            db,
            action=AuditAction.POLICY_VERSION_ACTIVATED,
            actor_type=AuditActorType.ADMIN,
            actor_user_id=admin_user_id,
            resource_type=AuditResourceType.POLICY,
            resource_id=target.version_id,
            metadata={
                "previous_version": prev_code,
                "new_version": target.version_code,
                "reconciled_open_grievances": reconciled_count,
                "outcome_reason": f"{prev_code}_to_{target.version_code}",
            },
        )
        db.commit()

    return PolicyActivationResponse(
        version_id=target.version_id,
        version_code=target.version_code,
        previous_active_version_code=prev_code,
        status=target.status,
        activated_at=target.activated_at,
        reconciled_open_grievances=reconciled_count,
        grievances_missing_fields=missing_count,
        idempotent_replay=False,
        activation_request_id=cleaned_req_id,
    )
