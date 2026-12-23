"""Phase 4.3 Intelligent Triage & Department Routing service."""

import json

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import (
    AIErrorCode,
    AIGatewayError,
    AIProviderName,
    AIRequest,
    AgentExecutionMetadata,
    LLMGateway,
    add_ai_domain_audit,
    add_gateway_success_audit,
    build_ai_config,
    default_prompt_registry,
    record_gateway_failure_audit,
    redact_grievance_text,
)
from app.ai.triage_audit import (
    AI_TRIAGE_GUARDRAIL_APPLIED_ACTION,
    AI_TRIAGE_REQUESTED_ACTION,
    AI_TRIAGE_REVIEW_REQUIRED_ACTION,
    AI_TRIAGE_REVIEWED_ACTION,
    AiTriageGuardrailAppliedMetadata,
    AiTriageRequestedMetadata,
    AiTriageReviewedMetadata,
    AiTriageReviewRequiredMetadata,
    ensure_triage_audit_schemas_registered,
)
from app.ai.triage_contracts import (
    TriageModelOutput,
    TriagePolicyDecision,
    TriagePriority,
    TriageReviewStatus,
)
from app.ai.triage_policy import (
    build_triage_fallback,
    evaluate_triage_policy,
    map_triage_priority_to_grievance,
)
from app.config import settings
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditAgentName,
    AuditOutcome,
    AuditResourceType,
)
from app.models.category_master import GrievanceCategoryMaster
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance, GrievanceStatus
from app.models.triage_recommendation import GrievanceTriageRecommendation
from app.models.user import User, UserRole
from app.schemas.audit import AiAssignmentRecommendedMetadata
from app.schemas.triage import (
    TriageRecommendationResponse,
    TriageReviewAction,
    TriageReviewRequest,
)
from app.services.audit_service import add_success_audit, record_business_failure_audit
from app.services.category_policy import CategoryPolicy, build_policy_from_record
from app.services.grievance_service import normalize_grievance_id
from app.services.lifecycle_service import (
    _auth_fail_dict,
    _discard_clean_read_tx,
    _lock_ctx,
    _lock_grievance,
    _lock_users,
    _unauthorized,
)

_NON_TRIAGEABLE_STATUSES = {
    GrievanceStatus.CLOSED.value,
    GrievanceStatus.REJECTED.value,
}


def get_triage_llm_gateway() -> LLMGateway:
    """Dependency factory providing the shared Phase 4.1 LLMGateway."""
    return LLMGateway(config=build_ai_config(settings))


def _load_triage_taxonomies(
    db: Session,
) -> tuple[str, dict[str, CategoryPolicy], str, dict[str, DepartmentDirectory]]:
    cat_records = db.scalars(
        select(GrievanceCategoryMaster).order_by(GrievanceCategoryMaster.category_id)
    ).all()
    policy_map: dict[str, CategoryPolicy] = {}
    cat_lines: list[str] = []
    for rec in cat_records:
        pol = build_policy_from_record(rec)
        policy_map[pol.category_id] = pol
        cat_lines.append(
            f"{pol.category_id} | {pol.category} | {pol.subcategory} | dept={pol.responsible_department_id} | default_priority={pol.default_priority}"
        )

    dept_records = db.scalars(
        select(DepartmentDirectory).order_by(DepartmentDirectory.department_id)
    ).all()
    dept_map: dict[str, DepartmentDirectory] = {}
    dept_lines: list[str] = []
    for dept in dept_records:
        dept_map[dept.department_id] = dept
        dept_lines.append(f"{dept.department_id} | {dept.department_name} | {dept.service_scope}")

    return (
        "\n".join(cat_lines) if cat_lines else "No categories configured.",
        policy_map,
        "\n".join(dept_lines) if dept_lines else "No departments configured.",
        dept_map,
    )


def to_triage_response(record: GrievanceTriageRecommendation) -> TriageRecommendationResponse:
    """Serialize a GrievanceTriageRecommendation ORM row into its API DTO."""
    return TriageRecommendationResponse(
        triage_id=record.triage_id,
        grievance_id=record.grievance_id,
        requested_by_user_id=record.requested_by_user_id,
        ai_category_id=record.ai_category_id,
        ai_department_id=record.ai_department_id,
        ai_priority=TriagePriority(record.ai_priority),
        ai_confidence=record.ai_confidence,
        ai_model_name=record.ai_model_name,
        ai_provider=record.ai_provider,
        effective_category_id=record.effective_category_id,
        effective_department_id=record.effective_department_id,
        effective_priority=TriagePriority(record.effective_priority),
        reasoning_summary=record.reasoning_summary,
        evidence=list(record.evidence_json or []),
        requires_human_review=record.requires_human_review,
        review_reasons=list(record.review_reasons_json or []),
        recommended_next_step=record.recommended_next_step,
        policy_guardrail_applied=record.policy_guardrail_applied,
        fallback_used=record.fallback_used,
        review_status=TriageReviewStatus(record.review_status),
        reviewed_by_user_id=record.reviewed_by_user_id,
        reviewed_at=record.reviewed_at,
        reviewer_notes=record.reviewer_notes,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def run_grievance_triage(
    db: Session,
    *,
    acting_admin: User,
    grievance_id: str,
    llm_gateway: LLMGateway,
) -> GrievanceTriageRecommendation:
    """Run lock-free AI triage, apply deterministic guardrails, and persist atomically."""
    ensure_triage_audit_schemas_registered()
    cleaned_gid = normalize_grievance_id(grievance_id)
    admin_id = acting_admin.user_id
    expected_tv = acting_admin.token_version

    # ------------------------------------------------------------------
    # Phase 1: Short read snapshot (close transaction BEFORE LLM call)
    # ------------------------------------------------------------------
    grievance_snap = db.get(Grievance, cleaned_gid)
    if grievance_snap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Grievance not found.",
        )
    if grievance_snap.status in _NON_TRIAGEABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot run triage for grievance in status '{grievance_snap.status}'.",
        )

    cat_catalog_text, policy_map, dept_catalog_text, dept_map = _load_triage_taxonomies(db)
    is_sensitive = bool(grievance_snap.policy_sensitive)
    is_identity_hiding = bool(grievance_snap.policy_identity_hiding)
    snap_title = grievance_snap.title
    snap_text = grievance_snap.complaint_text
    snap_lang = grievance_snap.input_language
    snap_taluka = grievance_snap.broad_location_taluka
    snap_locality = grievance_snap.broad_location_locality
    snap_cat_id = grievance_snap.category_id
    snap_dept_id = grievance_snap.department_id
    snap_priority = grievance_snap.priority
    db.rollback()

    # ------------------------------------------------------------------
    # Phase 2: Lock-free PII redaction + AI Gateway + deterministic policy
    # ------------------------------------------------------------------
    combined_input = f"Title: {snap_title}\nComplaint: {snap_text}"
    redaction_res = redact_grievance_text(
        combined_input,
        policy_sensitive=is_sensitive,
        policy_identity_hiding=is_identity_hiding,
    )
    grievance_meta_json = json.dumps(
        {
            "input_language": snap_lang,
            "broad_location_taluka": snap_taluka,
            "broad_location_locality": snap_locality,
            "submitted_category_id": snap_cat_id,
            "current_department_id": snap_dept_id,
            "current_priority": snap_priority,
        },
        ensure_ascii=False,
    )
    rendered = default_prompt_registry.render(
        "triage.classify_and_route",
        version="v1",
        variables={
            "category_catalog": cat_catalog_text,
            "department_directory": dept_catalog_text,
            "grievance_meta": grievance_meta_json,
            "redacted_grievance_text": redaction_res.redacted_text or "[REDACTED]",
        },
    )
    correlation_id = get_correlation_id()
    exec_meta = AgentExecutionMetadata(
        agent_name=AuditAgentName.CLASSIFICATION_AGENT,
        correlation_id=correlation_id,
        grievance_id=cleaned_gid,
        prompt_id=rendered.metadata.prompt_id,
        prompt_version=rendered.metadata.version,
        redaction_mode=redaction_res.summary.mode,
        policy_sensitive=is_sensitive,
        policy_identity_hiding=is_identity_hiding,
    )

    ai_response = None
    ai_output: TriageModelOutput | None = None
    ai_failure_reason: str | None = None
    try:
        ai_response = llm_gateway.execute_structured(
            AIRequest(
                system_instruction=rendered.system_instruction,
                user_content=rendered.user_content,
                output_schema=TriageModelOutput,
                execution=exec_meta,
            )
        )
        assert isinstance(ai_response.output, TriageModelOutput)
        ai_output = ai_response.output
    except AIGatewayError as exc:
        ai_failure_reason = exc.code.value
        record_gateway_failure_audit(
            db,
            execution=exec_meta,
            model_name=llm_gateway.config.default_model,
            provider=llm_gateway.provider.provider_name,
            error=exc,
            latency_ms=0,
            redactions_applied=redaction_res.summary.redactions_applied,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=cleaned_gid,
            raise_on_audit_failure=False,
        )

    # ------------------------------------------------------------------
    # Phase 3: Atomic write TX under global lock order users -> grievances
    # ------------------------------------------------------------------
    failure_audit: dict | None = None
    try:
        with _lock_ctx(db):
            _discard_clean_read_tx(db)

            locked_users = _lock_users(db, [admin_id])
            live_admin = locked_users.get(admin_id)
            if (
                live_admin is None
                or live_admin.role != UserRole.ADMIN.value
                or not live_admin.is_active
                or live_admin.token_version != expected_tv
            ):
                failure_audit = _auth_fail_dict(
                    live_user=live_admin,
                    user_id=admin_id,
                    route_name="triage_grievance_endpoint",
                    expected_role=UserRole.ADMIN.value,
                )
                db.rollback()
                raise _unauthorized()

            grievance = _lock_grievance(db, cleaned_gid)
            if grievance is None:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Grievance not found.",
                )
            if grievance.status in _NON_TRIAGEABLE_STATUSES:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot run triage for grievance in status '{grievance.status}'.",
                )

            if ai_output is not None and ai_response is not None:
                decision: TriagePolicyDecision = evaluate_triage_policy(
                    grievance=grievance,
                    ai_output=ai_output,
                    policy_map=policy_map,
                    department_map=dept_map,
                    low_confidence_threshold=settings.triage_low_confidence_threshold,
                    high_risk_priorities=settings.triage_high_risk_priorities,
                )
                ai_cat_id = ai_output.category_id
                ai_dept_id = ai_output.department_id
                ai_prio = ai_output.priority
                ai_conf = ai_output.confidence
                ai_model = ai_response.model.resolved_model
                ai_prov = ai_response.model.provider.value
            else:
                decision = build_triage_fallback(
                    grievance=grievance,
                    policy_map=policy_map,
                    department_map=dept_map,
                    reason_detail=ai_failure_reason or AIErrorCode.PROVIDER_UNAVAILABLE.value,
                )
                ai_cat_id = None
                ai_dept_id = None
                ai_prio = decision.priority
                ai_conf = 0.0
                ai_model = None
                ai_prov = None

            now = utc_now()
            rec = GrievanceTriageRecommendation(
                grievance_id=grievance.grievance_id,
                requested_by_user_id=admin_id,
                ai_category_id=ai_cat_id,
                ai_department_id=ai_dept_id,
                ai_priority=ai_prio.value,
                ai_confidence=ai_conf,
                ai_model_name=ai_model,
                ai_provider=ai_prov,
                effective_category_id=decision.category_id,
                effective_department_id=decision.department_id,
                effective_priority=decision.priority.value,
                reasoning_summary=decision.reasoning_summary,
                evidence_json=list(decision.evidence),
                requires_human_review=decision.requires_human_review,
                review_reasons_json=list(decision.review_reasons),
                recommended_next_step=decision.recommended_next_step,
                policy_guardrail_applied=decision.policy_guardrail_applied,
                fallback_used=decision.fallback_used,
                review_status=TriageReviewStatus.PENDING_REVIEW.value,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()

            # 1) Triage requested audit (ADMIN actor)
            add_success_audit(
                db,
                action=AI_TRIAGE_REQUESTED_ACTION,
                actor_type=AuditActorType.ADMIN,
                actor_user_id=admin_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=grievance.grievance_id,
                policy_sensitive=grievance.policy_sensitive,
                policy_identity_hiding=grievance.policy_identity_hiding,
                has_grievance=True,
                correlation_id=correlation_id,
                metadata=AiTriageRequestedMetadata(
                    agent_name=AuditAgentName.CLASSIFICATION_AGENT.value,
                    grievance_status=grievance.status,
                    policy_sensitive=bool(grievance.policy_sensitive),
                    policy_identity_hiding=bool(grievance.policy_identity_hiding),
                    fallback_used=decision.fallback_used,
                    outcome_reason=(
                        "triage_fallback" if decision.fallback_used else "triage_completed"
                    ),
                ),
            )

            # 2) AI Gateway & assignment recommendation audits when AI ran
            if ai_response is not None and ai_model is not None:
                add_gateway_success_audit(
                    db,
                    response=ai_response,
                    redactions_applied=redaction_res.summary.redactions_applied,
                    resource_type=AuditResourceType.GRIEVANCE,
                    resource_id=grievance.grievance_id,
                )
                add_ai_domain_audit(
                    db,
                    action=AuditAction.AI_ASSIGNMENT_RECOMMENDED,
                    execution=exec_meta,
                    model_name=ai_model,
                    resource_type=AuditResourceType.GRIEVANCE,
                    resource_id=grievance.grievance_id,
                    metadata=AiAssignmentRecommendedMetadata(
                        agent_name=AuditAgentName.CLASSIFICATION_AGENT.value,
                        model_name=ai_model,
                        recommended_department_id=decision.department_id,
                        policy_rule=(
                            "IDENTITY_HIDING_HUMAN_REVIEW"
                            if grievance.policy_identity_hiding
                            else (
                                "SENSITIVE_HUMAN_REVIEW"
                                if grievance.policy_sensitive
                                else (
                                    "AUTO_RES_DISABLED_HUMAN_REVIEW"
                                    if grievance.policy_requires_human_review
                                    else "CATEGORY_MASTER_STANDARD"
                                )
                            )
                        ),
                        confidence=decision.confidence,
                        notification_simulated=True,
                        outcome_reason=(
                            "blocked_sensitive_policy"
                            if (grievance.policy_sensitive or grievance.policy_identity_hiding)
                            else "recommended"
                        ),
                    ),
                )

            # 3) Policy guardrail audit
            if decision.policy_guardrail_applied:
                add_success_audit(
                    db,
                    action=AI_TRIAGE_GUARDRAIL_APPLIED_ACTION,
                    actor_type=AuditActorType.SYSTEM,
                    actor_user_id=None,
                    resource_type=AuditResourceType.GRIEVANCE,
                    resource_id=grievance.grievance_id,
                    policy_sensitive=grievance.policy_sensitive,
                    policy_identity_hiding=grievance.policy_identity_hiding,
                    has_grievance=True,
                    correlation_id=correlation_id,
                    metadata=AiTriageGuardrailAppliedMetadata(
                        agent_name=AuditAgentName.POLICY_AGENT.value,
                        effective_category_id=decision.category_id,
                        effective_department_id=decision.department_id,
                        ai_priority=ai_prio,
                        effective_priority=decision.priority,
                        confidence=decision.confidence,
                        fallback_used=decision.fallback_used,
                        reason_count=len(decision.review_reasons),
                        outcome_reason=(
                            "fallback_applied" if decision.fallback_used else "guardrail_enforced"
                        ),
                    ),
                )

            # 4) Human review required audit
            if decision.requires_human_review:
                add_success_audit(
                    db,
                    action=AI_TRIAGE_REVIEW_REQUIRED_ACTION,
                    actor_type=AuditActorType.SYSTEM,
                    actor_user_id=None,
                    resource_type=AuditResourceType.GRIEVANCE,
                    resource_id=grievance.grievance_id,
                    policy_sensitive=grievance.policy_sensitive,
                    policy_identity_hiding=grievance.policy_identity_hiding,
                    has_grievance=True,
                    correlation_id=correlation_id,
                    metadata=AiTriageReviewRequiredMetadata(
                        agent_name=AuditAgentName.POLICY_AGENT.value,
                        effective_priority=decision.priority,
                        confidence=decision.confidence,
                        reason_count=max(1, len(decision.review_reasons)),
                        outcome_reason="human_review_required",
                    ),
                )

            db.commit()
            db.refresh(rec)
            return rec
    except HTTPException:
        if db.in_transaction():
            db.rollback()
        if failure_audit is not None:
            record_business_failure_audit(db, **failure_audit)
        raise
    except Exception:
        if db.in_transaction():
            db.rollback()
        raise


def list_grievance_triage_recommendations(
    db: Session,
    *,
    grievance_id: str,
) -> list[GrievanceTriageRecommendation]:
    """Return persisted triage recommendations for a grievance ordered newest-first."""
    cleaned_gid = normalize_grievance_id(grievance_id)
    grievance = db.get(Grievance, cleaned_gid)
    if grievance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Grievance not found.",
        )
    return list(
        db.scalars(
            select(GrievanceTriageRecommendation)
            .where(GrievanceTriageRecommendation.grievance_id == cleaned_gid)
            .order_by(GrievanceTriageRecommendation.created_at.desc())
        ).all()
    )


def review_triage_recommendation(
    db: Session,
    *,
    acting_admin: User,
    grievance_id: str,
    triage_id: str,
    payload: TriageReviewRequest,
) -> GrievanceTriageRecommendation:
    """Human Admin accepts, modifies, or rejects a persisted triage recommendation."""
    ensure_triage_audit_schemas_registered()
    cleaned_gid = normalize_grievance_id(grievance_id)
    cleaned_tid = normalize_grievance_id(triage_id)
    admin_id = acting_admin.user_id
    expected_tv = acting_admin.token_version
    correlation_id = get_correlation_id()
    failure_audit: dict | None = None

    try:
        with _lock_ctx(db):
            _discard_clean_read_tx(db)

            locked_users = _lock_users(db, [admin_id])
            live_admin = locked_users.get(admin_id)
            if (
                live_admin is None
                or live_admin.role != UserRole.ADMIN.value
                or not live_admin.is_active
                or live_admin.token_version != expected_tv
            ):
                failure_audit = _auth_fail_dict(
                    live_user=live_admin,
                    user_id=admin_id,
                    route_name="review_grievance_triage_endpoint",
                    expected_role=UserRole.ADMIN.value,
                )
                db.rollback()
                raise _unauthorized()

            grievance = _lock_grievance(db, cleaned_gid)
            if grievance is None:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Grievance not found.",
                )

            rec = db.scalar(
                select(GrievanceTriageRecommendation).where(
                    GrievanceTriageRecommendation.triage_id == cleaned_tid,
                    GrievanceTriageRecommendation.grievance_id == cleaned_gid,
                )
            )
            if rec is None:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Triage recommendation not found.",
                )
            if rec.review_status != TriageReviewStatus.PENDING_REVIEW.value:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Triage recommendation already reviewed ({rec.review_status}).",
                )
            if grievance.status in _NON_TRIAGEABLE_STATUSES:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot review triage for grievance in status '{grievance.status}'.",
                )

            now = utc_now()
            dept_changed = False
            prio_changed = False

            if payload.action == TriageReviewAction.REJECT:
                rec.review_status = TriageReviewStatus.REJECTED.value
                outcome_reason = "rejected"
            else:
                if payload.action == TriageReviewAction.ACCEPT:
                    if payload.department_id is not None or payload.priority is not None:
                        db.rollback()
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="ACCEPT must not include department_id or priority overrides; use MODIFY instead.",
                        )
                    target_dept = rec.effective_department_id
                    target_prio = TriagePriority(rec.effective_priority)
                    rec.review_status = TriageReviewStatus.ACCEPTED.value
                    outcome_reason = "accepted"
                else:
                    target_dept = payload.department_id or rec.effective_department_id
                    target_prio = payload.priority or TriagePriority(rec.effective_priority)
                    if payload.department_id is not None:
                        dept_row = db.get(DepartmentDirectory, target_dept)
                        if dept_row is None:
                            db.rollback()
                            raise HTTPException(
                                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                                detail=f"Unknown department_id '{target_dept}'.",
                            )
                    rec.review_status = TriageReviewStatus.MODIFIED.value
                    outcome_reason = "modified"

                dept_changed = target_dept != grievance.department_id
                mapped_g_prio = map_triage_priority_to_grievance(
                    target_prio,
                    minimum_grievance_priority=grievance.policy_default_priority,
                )
                prio_changed = mapped_g_prio.value != grievance.priority

                rec.effective_department_id = target_dept
                rec.effective_priority = target_prio.value
                grievance.department_id = target_dept
                grievance.priority = mapped_g_prio.value
                grievance.updated_at = now

            rec.reviewed_by_user_id = admin_id
            rec.reviewed_at = now
            rec.reviewer_notes = payload.reviewer_notes
            rec.updated_at = now

            add_success_audit(
                db,
                action=AI_TRIAGE_REVIEWED_ACTION,
                actor_type=AuditActorType.ADMIN,
                actor_user_id=admin_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=grievance.grievance_id,
                policy_sensitive=grievance.policy_sensitive,
                policy_identity_hiding=grievance.policy_identity_hiding,
                has_grievance=True,
                correlation_id=correlation_id,
                metadata=AiTriageReviewedMetadata(
                    review_status=TriageReviewStatus(rec.review_status),
                    effective_department_id=rec.effective_department_id,
                    effective_priority=TriagePriority(rec.effective_priority),
                    department_changed=dept_changed,
                    priority_changed=prio_changed,
                    outcome_reason=outcome_reason,  # type: ignore[arg-type]
                ),
            )
            db.commit()
            db.refresh(rec)
            return rec
    except HTTPException:
        if db.in_transaction():
            db.rollback()
        if failure_audit is not None:
            record_business_failure_audit(db, **failure_audit)
        raise
    except Exception:
        if db.in_transaction():
            db.rollback()
        raise
