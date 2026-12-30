"""Citizen missing-information follow-up service (Extension 1 Phase 5)."""

import hashlib
import json
from typing import Any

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
from app.models.grievance import Grievance, GrievanceStatus
from app.models.policy_version import (
    GrievancePolicyReconciliation,
    GrievancePolicyState,
    PolicyField,
    PolicyVersion,
)
from app.models.user import User
from app.schemas.audit import AuditMetadataBase, register_audit_event_schema
from app.ai.sla_engine import calculate_sla_status
from app.schemas.grievance import (
    CitizenFollowUpResponse,
    CitizenPolicyFollowUpStateResponse,
    CitizenSlaSummaryResponse,
    PolicyFieldPromptItem,
)
from app.services.active_policy_resolver import (
    list_active_fields,
    resolve_effective_policy_for_category,
)
from app.services.audit_service import add_success_audit
from app.services.grievance_service import normalize_grievance_id, normalize_idempotency_key
from app.services.policy_field_validator import _validate_single_value

_CLOSED_OR_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        GrievanceStatus.RESOLVED.value,
        GrievanceStatus.CLOSED.value,
        GrievanceStatus.REJECTED.value,
    }
)


class CitizenFollowUpAuditMetadata(AuditMetadataBase):
    """Privacy-safe audit metadata for citizen follow-up submissions (never logs raw answers)."""

    policy_version: str
    remaining_missing_count: int
    outcome_reason: str


def _build_citizen_followup_summary(meta: AuditMetadataBase, outcome) -> str:
    assert isinstance(meta, CitizenFollowUpAuditMetadata)
    return (
        f"Citizen follow-up {outcome.value.lower()} "
        f"(policy={meta.policy_version}, remaining_missing={meta.remaining_missing_count}, "
        f"reason={meta.outcome_reason})."
    )


register_audit_event_schema(
    AuditAction.CITIZEN_FOLLOWUP_SUBMITTED.value,
    CitizenFollowUpAuditMetadata,
    summary_builder=_build_citizen_followup_summary,
)


def _compute_followup_hash(answers_json: dict[str, Any]) -> str:
    encoded = json.dumps(
        answers_json,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _missing_field_prompts(
    field_defs: dict[str, PolicyField],
    missing_ids: list[str],
) -> list[PolicyFieldPromptItem]:
    items: list[PolicyFieldPromptItem] = []
    for fid in missing_ids:
        fdef = field_defs.get(fid)
        items.append(
            PolicyFieldPromptItem(
                field_id=fid,
                prompt=fdef.prompt if fdef else fid,
                type=fdef.field_type if fdef else "text",
                constraint=fdef.constraint_expr if fdef else "",
            )
        )
    return items


def build_citizen_policy_state_dto(
    db: Session,
    grievance_id: str,
) -> CitizenPolicyFollowUpStateResponse | None:
    """Build citizen-safe policy state DTO for a grievance if GrievancePolicyState exists."""
    state = db.get(GrievancePolicyState, grievance_id)
    if state is None:
        return None
    ver = db.get(PolicyVersion, state.effective_policy_version_id)
    field_defs = (
        {f.field_id: f for f in list_active_fields(db, version=ver)}
        if ver is not None
        else {}
    )
    missing_ids = list(state.missing_required_fields_json or [])
    return CitizenPolicyFollowUpStateResponse(
        effective_policy_version_code=state.effective_policy_version_code,
        effective_department_id=state.effective_department_id,
        effective_sla_days=state.effective_sla_days,
        effective_sla_due_at=state.effective_sla_due_at,
        missing_required_fields=_missing_field_prompts(field_defs, missing_ids),
        answers_json=dict(state.answers_json or {}),
    )


def build_citizen_sla_summary_dto(
    db: Session,
    grievance: Grievance,
    *,
    now_utc=None,
) -> CitizenSlaSummaryResponse:
    """Build citizen-safe SLA summary from stored effective policy snapshot or legacy fallback."""
    from datetime import timezone

    state = db.get(GrievancePolicyState, grievance.grievance_id)
    if state is not None:
        due_at = state.effective_sla_due_at
        sla_days = int(state.effective_sla_days)
        based_on_snapshot = True
        version_code = state.effective_policy_version_code
    else:
        due_at = grievance.sla_due_at
        sla_days = int(grievance.policy_sla_days)
        based_on_snapshot = False
        version_code = None

    created = grievance.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if due_at is not None and due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)

    assessment = calculate_sla_status(
        created_at=created,
        sla_due_at=due_at,
        policy_sla_days=sla_days,
        now_utc=now_utc,
    )
    is_terminal = grievance.status in _CLOSED_OR_TERMINAL_STATUSES
    return CitizenSlaSummaryResponse(
        sla_due_at=due_at,
        sla_days=sla_days,
        elapsed_hours=assessment.elapsed_hours,
        remaining_hours=assessment.remaining_hours,
        utilization_ratio=assessment.utilization_ratio,
        risk_level=assessment.risk_level.value,
        is_overdue=(not is_terminal) and (assessment.remaining_hours < 0.0),
        based_on_policy_snapshot=based_on_snapshot,
        policy_version_code=version_code,
    )


def submit_citizen_followup_answers(
    db: Session,
    *,
    citizen: User,
    grievance_id: str,
    answers_json: dict[str, Any],
    idempotency_key: str | None,
) -> CitizenFollowUpResponse:
    """Validate and merge partial/complete follow-up answers against the grievance's stored policy version."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    cleaned_key = normalize_idempotency_key(idempotency_key)
    key_hash = hashlib.sha256(cleaned_key.encode("utf-8")).hexdigest()
    req_tag = f"followup:{key_hash}"
    req_hash = _compute_followup_hash(answers_json)
    expected_reason = f"followup:{req_hash}"

    with sqlite_write_ctx(db):
        grievance = db.scalar(
            select(Grievance)
            .where(Grievance.grievance_id == cleaned_gid)
            .with_for_update()
        )
        if grievance is None or grievance.citizen_user_id != citizen.user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Grievance not found.",
            )

        if grievance.status in _CLOSED_OR_TERMINAL_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Grievance in status '{grievance.status}' cannot accept follow-up answers."
                ),
            )

        state = db.scalar(
            select(GrievancePolicyState)
            .where(GrievancePolicyState.grievance_id == grievance.grievance_id)
            .with_for_update()
        )
        if state is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No effective policy state is attached to this grievance.",
            )

        existing_rec = db.scalar(
            select(GrievancePolicyReconciliation).where(
                GrievancePolicyReconciliation.grievance_id == grievance.grievance_id,
                GrievancePolicyReconciliation.activation_request_id == req_tag,
            )
        )
        stored_ver = db.get(PolicyVersion, state.effective_policy_version_id)
        if stored_ver is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Stored policy version for grievance could not be resolved.",
            )

        field_defs = {f.field_id: f for f in list_active_fields(db, version=stored_ver)}

        if existing_rec is not None:
            if existing_rec.reconciliation_reason == expected_reason:
                rem_ids = list(state.missing_required_fields_json or [])
                return CitizenFollowUpResponse(
                    grievance_id=grievance.grievance_id,
                    effective_policy_version_code=state.effective_policy_version_code,
                    missing_required_fields=_missing_field_prompts(field_defs, rem_ids),
                    answers_json=dict(state.answers_json or {}),
                    completed=len(rem_ids) == 0,
                    idempotent_replay=True,
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency-Key already used with different follow-up answers.",
            )

        # Validate newly supplied answers against the grievance's STORED policy version
        field_errors: list[dict[str, Any]] = []
        validated_new: dict[str, Any] = {}
        for key, val in answers_json.items():
            fdef = field_defs.get(key)
            if fdef is None:
                field_errors.append(
                    {
                        "field_id": key,
                        "prompt": None,
                        "error_code": "UNKNOWN_FIELD",
                        "message": f"Field '{key}' is not declared in policy {stored_ver.version_code}.",
                    }
                )
                continue
            cleaned_val, err = _validate_single_value(fdef, val)
            if err is not None:
                field_errors.append(
                    {
                        "field_id": err.field_id,
                        "prompt": err.prompt,
                        "error_code": err.error_code,
                        "message": err.message,
                    }
                )
            else:
                validated_new[key] = cleaned_val

        if field_errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "message": "Follow-up field validation failed.",
                    "policy_version": stored_ver.version_code,
                    "field_errors": field_errors,
                },
            )

        eff = resolve_effective_policy_for_category(
            db,
            category_id=grievance.category_id,
            taluka=grievance.broad_location_taluka,
            version=stored_ver,
        )
        merged_answers = {**(state.answers_json or {}), **validated_new}
        remaining_missing = [
            req_id
            for req_id in eff.required_fields
            if req_id not in merged_answers or merged_answers[req_id] is None
        ]

        now = utc_now()
        state.answers_json = merged_answers
        state.missing_required_fields_json = remaining_missing
        state.updated_at = now

        db.add(
            GrievancePolicyReconciliation(
                grievance_id=grievance.grievance_id,
                policy_version_before=state.effective_policy_version_code,
                policy_version_after=state.effective_policy_version_code,
                previous_department_id=state.effective_department_id,
                new_department_id=state.effective_department_id,
                previous_sla_days=state.effective_sla_days,
                new_sla_days=state.effective_sla_days,
                previous_due_at=state.effective_sla_due_at,
                new_due_at=state.effective_sla_due_at,
                missing_fields_json=remaining_missing,
                reconciliation_reason=expected_reason,
                activation_request_id=req_tag,
                actor_user_id=citizen.user_id,
            )
        )

        add_success_audit(
            db,
            action=AuditAction.CITIZEN_FOLLOWUP_SUBMITTED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance.grievance_id,
            policy_sensitive=bool(grievance.policy_sensitive),
            policy_identity_hiding=bool(grievance.policy_identity_hiding),
            has_grievance=True,
            metadata={
                "policy_version": stored_ver.version_code,
                "remaining_missing_count": len(remaining_missing),
                "outcome_reason": "completed" if not remaining_missing else "partial",
            },
        )
        db.commit()

    return CitizenFollowUpResponse(
        grievance_id=grievance.grievance_id,
        effective_policy_version_code=state.effective_policy_version_code,
        missing_required_fields=_missing_field_prompts(field_defs, remaining_missing),
        answers_json=merged_answers,
        completed=len(remaining_missing) == 0,
        idempotent_replay=False,
    )
