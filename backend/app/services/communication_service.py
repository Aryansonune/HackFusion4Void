"""Phase 4.11 Citizen Communication Intelligence service.

SECURITY & PRIVACY INVARIANTS:
- Context is built ONLY from verified citizen-safe case fields (status, department,
  category, citizen-visible timeline summaries, active assignment timestamp, and
  APPROVED recommendation summaries).
- NEVER includes internal investigation notes, confidential officer comments, unapproved
  AI recommendations, or other citizens' PII.
- AI drafts; authorized officers edit and approve; approved content is frozen at approval.
- Citizen endpoint returns ONLY APPROVED/QUEUED/SENT communications belonging to that
  citizen's own grievance, without drafts, review comments, or internal metadata.
"""

import json

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import (
    AIGatewayError,
    AIRequest,
    AgentExecutionMetadata,
    LLMGateway,
    add_gateway_success_audit,
    build_ai_config,
    default_prompt_registry,
    record_gateway_failure_audit,
    redact_grievance_text,
)
from app.ai.communication_audit import (
    AI_COMMUNICATION_GENERATED_ACTION,
    COMMUNICATION_ACCESS_DENIED_ACTION,
    COMMUNICATION_DRAFT_EDITED_ACTION,
    COMMUNICATION_REVIEWED_ACTION,
    COMMUNICATION_SEND_ATTEMPTED_ACTION,
    COMMUNICATION_SUBMITTED_ACTION,
    AiCommunicationGeneratedMetadata,
    CommunicationAccessDeniedMetadata,
    CommunicationDraftEditedMetadata,
    CommunicationReviewedMetadata,
    CommunicationSendAttemptedMetadata,
    CommunicationSubmittedMetadata,
    ensure_communication_audit_schemas_registered,
)
from app.ai.communication_contracts import CommunicationDraftModelOutput
from app.ai.errors import sanitize_error_message
from app.config import settings
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import (
    AuditActorType,
    AuditAgentName,
    AuditOutcome,
    AuditResourceType,
)
from app.models.communication import (
    CitizenCommunication,
    CommunicationDeliveryStatus,
    CommunicationLanguage,
    CommunicationStatus,
    CommunicationType,
)
from app.models.grievance import Grievance
from app.models.grievance_assignment import GrievanceAssignment
from app.models.grievance_status_history import GrievanceStatusHistory
from app.models.resolution_recommendation import (
    RecommendationStatus,
    ResolutionRecommendation,
)
from app.models.user import User, UserRole
from app.schemas.communication import (
    CitizenCommunicationListResponse,
    CitizenCommunicationPublicResponse,
    EditCommunicationDraftRequest,
    GenerateCommunicationRequest,
    OfficerCommunicationResponse,
    ReviewCommunicationRequest,
    SubmitCommunicationReviewRequest,
)
from app.services.audit_service import (
    add_success_audit,
    build_audit_log_entry,
    record_business_failure_audit,
)
from app.services.communication_delivery import (
    CommunicationDeliveryProvider,
    get_communication_delivery_provider,
)
from app.services.lifecycle_service import _lock_ctx, _lock_users

_ALLOWED_COMM_TRANSITIONS: dict[str, frozenset[str]] = {
    CommunicationStatus.DRAFT.value: frozenset({CommunicationStatus.PENDING_REVIEW.value}),
    CommunicationStatus.NEEDS_REVISION.value: frozenset({CommunicationStatus.PENDING_REVIEW.value}),
    CommunicationStatus.PENDING_REVIEW.value: frozenset(
        {
            CommunicationStatus.APPROVED.value,
            CommunicationStatus.REJECTED.value,
            CommunicationStatus.NEEDS_REVISION.value,
        }
    ),
    CommunicationStatus.APPROVED.value: frozenset({CommunicationStatus.QUEUED.value}),
    CommunicationStatus.FAILED.value: frozenset({CommunicationStatus.QUEUED.value}),
    CommunicationStatus.QUEUED.value: frozenset(
        {CommunicationStatus.SENT.value, CommunicationStatus.FAILED.value}
    ),
    CommunicationStatus.REJECTED.value: frozenset(),
    CommunicationStatus.SENT.value: frozenset(),
}

_CITIZEN_VISIBLE_STATUSES: frozenset[str] = frozenset(
    {
        CommunicationStatus.APPROVED.value,
        CommunicationStatus.QUEUED.value,
        CommunicationStatus.SENT.value,
    }
)


def get_communication_llm_gateway() -> LLMGateway:
    return LLMGateway(config=build_ai_config(settings))


def _actor_type(user: User) -> AuditActorType:
    return AuditActorType.ADMIN if user.role == UserRole.ADMIN.value else AuditActorType.OFFICER


def _is_protected(grievance: Grievance) -> bool:
    return bool(grievance.policy_sensitive or grievance.policy_identity_hiding)


def _check_officer_access(db: Session, *, user: User, grievance: Grievance) -> None:
    ensure_communication_audit_schemas_registered()
    correlation_id = get_correlation_id()

    if user.role not in {UserRole.OFFICER.value, UserRole.ADMIN.value}:
        record_business_failure_audit(
            db,
            action=COMMUNICATION_ACCESS_DENIED_ACTION,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance.grievance_id,
            outcome=AuditOutcome.DENIED,
            correlation_id=correlation_id,
            metadata=CommunicationAccessDeniedMetadata(
                actor_role=user.role,
                department_id=grievance.department_id,
                outcome_reason="role_denied",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized officers and admins can manage citizen communications.",
        )

    if user.role == UserRole.ADMIN.value:
        return

    if grievance.department_id != user.department_id:
        record_business_failure_audit(
            db,
            action=COMMUNICATION_ACCESS_DENIED_ACTION,
            actor_type=AuditActorType.OFFICER,
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance.grievance_id,
            outcome=AuditOutcome.DENIED,
            correlation_id=correlation_id,
            metadata=CommunicationAccessDeniedMetadata(
                actor_role=user.role,
                department_id=grievance.department_id,
                outcome_reason="cross_department_denied",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Officers cannot access communications for another department's grievance.",
        )

    if _is_protected(grievance) and not user.can_handle_sensitive:
        record_business_failure_audit(
            db,
            action=COMMUNICATION_ACCESS_DENIED_ACTION,
            actor_type=AuditActorType.OFFICER,
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance.grievance_id,
            outcome=AuditOutcome.DENIED,
            correlation_id=correlation_id,
            metadata=CommunicationAccessDeniedMetadata(
                actor_role=user.role,
                department_id=grievance.department_id,
                outcome_reason="sensitive_clearance_required",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sensitive grievance clearance is required for this grievance.",
        )


def _build_verified_citizen_context(
    db: Session,
    *,
    grievance: Grievance,
) -> tuple[dict[str, object], list[str], int]:
    """Assemble strictly verified, citizen-safe facts (zero internal notes or unapproved AI)."""
    sensitive = bool(grievance.policy_sensitive)
    identity_hiding = bool(grievance.policy_identity_hiding)

    # Citizen-visible timeline entries only (internal_note is NEVER read or included)
    history_rows = list(
        db.scalars(
            select(GrievanceStatusHistory)
            .where(GrievanceStatusHistory.grievance_id == grievance.grievance_id)
            .order_by(GrievanceStatusHistory.created_at.asc())
            .limit(8)
        ).all()
    )
    timeline_events: list[dict[str, str]] = []
    total_redactions = 0
    for row in history_rows:
        red = redact_grievance_text(
            row.citizen_summary,
            policy_sensitive=sensitive,
            policy_identity_hiding=identity_hiding,
        )
        total_redactions += red.summary.redactions_applied
        timeline_events.append(
            {
                "to_status": row.to_status,
                "summary": red.redacted_text,
                "recorded_at": row.created_at.isoformat(),
            }
        )

    active_assignment = db.scalar(
        select(GrievanceAssignment)
        .where(
            GrievanceAssignment.grievance_id == grievance.grievance_id,
            GrievanceAssignment.is_active.is_(True),
        )
        .limit(1)
    )

    # Only APPROVED recommendations may inform a citizen communication draft
    approved_rec = db.scalar(
        select(ResolutionRecommendation)
        .where(
            ResolutionRecommendation.grievance_id == grievance.grievance_id,
            ResolutionRecommendation.status == RecommendationStatus.APPROVED.value,
        )
        .order_by(ResolutionRecommendation.reviewed_at.desc())
        .limit(1)
    )

    verified_facts: list[str] = [
        f"Grievance ID: {grievance.grievance_id}",
        f"Current Status: {grievance.status}",
        f"Department: {grievance.policy_department_name} ({grievance.department_id})",
        f"Category: {grievance.policy_category} — {grievance.policy_subcategory}",
        f"Policy SLA Target: {grievance.policy_sla_days} day(s) (due {grievance.sla_due_at.date().isoformat()})",
    ]
    if active_assignment is not None:
        verified_facts.append(
            f"Assigned to department officer on {active_assignment.assigned_at.date().isoformat()}."
        )
    if grievance.resolution_summary:
        verified_facts.append(f"Recorded Resolution Summary: {grievance.resolution_summary}")
    if approved_rec is not None:
        verified_facts.append(
            f"Officer-Approved Next Step: {approved_rec.recommended_next_action}"
        )

    context_dict: dict[str, object] = {
        "grievance_id": grievance.grievance_id,
        "status": grievance.status,
        "department_id": grievance.department_id,
        "department_name": grievance.policy_department_name,
        "category": grievance.policy_category,
        "subcategory": grievance.policy_subcategory,
        "sla_due_date": grievance.sla_due_at.date().isoformat(),
        "assigned_at": active_assignment.assigned_at.isoformat() if active_assignment else None,
        "approved_recommendation_action": (
            approved_rec.recommended_next_action if approved_rec else None
        ),
        "resolution_summary": grievance.resolution_summary,
        "citizen_timeline": timeline_events,
    }
    return context_dict, verified_facts, total_redactions


def _build_deterministic_fallback_draft(
    *,
    grievance: Grievance,
    communication_type: CommunicationType,
    language: CommunicationLanguage,
    approved_action: str | None,
) -> str:
    """Deterministic, zero-hallucination template in English, Hindi, or Marathi."""
    dept = grievance.policy_department_name
    gid = grievance.grievance_id
    st = grievance.status
    due = grievance.sla_due_at.date().isoformat()

    if language == CommunicationLanguage.MR:
        if communication_type == CommunicationType.CLARIFICATION_REQUEST:
            return (
                f"नागरिक तक्रार क्रमांक {gid}: आपली तक्रार सध्या '{st}' स्थितीत असून {dept} कडे आहे. "
                f"पुढील पडताळणीसाठी कृपया आवश्यक तपशील किंवा कागदपत्रे पोर्टलद्वारे उपलब्ध करून द्या. "
                f"नोंदवलेली SLA अंतिम तारीख: {due}."
            )
        extra = f" मंजूर पुढील कार्यवाही: {approved_action}" if approved_action else ""
        return (
            f"नागरिक तक्रार क्रमांक {gid}: आपली तक्रार सध्या '{st}' स्थितीत {dept} मार्फत प्रक्रियेत आहे "
            f"(अपेक्षित SLA तारीख: {due}).{extra} ही माहिती केवळ पडताळलेल्या नोंदींवर आधारित आहे."
        )

    if language == CommunicationLanguage.HI:
        if communication_type == CommunicationType.CLARIFICATION_REQUEST:
            return (
                f"शिकायत क्रमांक {gid}: आपकी शिकायत वर्तमान में '{st}' स्थिति में {dept} के पास है। "
                f"आगे की सत्यापन प्रक्रिया के लिए कृपया आवश्यक जानकारी या दस्तावेज़ साझा करें। "
                f"निर्धारित SLA तिथि: {due}।"
            )
        extra = f" स्वीकृत अगली कार्रवाई: {approved_action}" if approved_action else ""
        return (
            f"शिकायत क्रमांक {gid}: आपकी शिकायत वर्तमान में '{st}' स्थिति में {dept} द्वारा देखी जा रही है "
            f"(SLA तिथि: {due})।{extra} यह अद्यतन केवल सत्यापित अभिलेखों पर आधारित है।"
        )

    if communication_type == CommunicationType.CLARIFICATION_REQUEST:
        return (
            f"Grievance {gid}: Your complaint is currently in '{st}' status with {dept} "
            f"(SLA target date: {due}). To assist with verification, please provide any supporting "
            f"details requested through the portal. No site action is claimed unless officially recorded."
        )
    extra = f" Approved next step: {approved_action}" if approved_action else ""
    return (
        f"Grievance {gid}: Your complaint is currently in '{st}' status with {dept} "
        f"(recorded SLA target date: {due}).{extra} This update reflects verified case records only."
    )


def _to_officer_response(row: CitizenCommunication) -> OfficerCommunicationResponse:
    return OfficerCommunicationResponse(
        communication_id=row.communication_id,
        grievance_id=row.grievance_id,
        communication_type=CommunicationType(row.communication_type),
        language=CommunicationLanguage(row.language),
        draft_content=row.draft_content,
        final_content=row.final_content,
        verified_facts=list(row.verified_facts_json or []),
        source_context=dict(row.source_context_json or {}),
        ai_provider=row.ai_provider,
        ai_model_name=row.ai_model_name,
        prompt_id=row.prompt_id,
        prompt_version=row.prompt_version,
        fallback_used=row.fallback_used,
        status=CommunicationStatus(row.status),
        delivery_status=CommunicationDeliveryStatus(row.delivery_status),
        delivery_provider=row.delivery_provider,
        delivery_reference_id=row.delivery_reference_id,
        delivery_error_sanitized=row.delivery_error_sanitized,
        created_by_user_id=row.created_by_user_id,
        reviewed_by_user_id=row.reviewed_by_user_id,
        review_comment=row.review_comment,
        approved_at=row.approved_at,
        queued_at=row.queued_at,
        delivered_at=row.delivered_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def generate_communication_draft(
    db: Session,
    *,
    user: User,
    grievance_id: str,
    payload: GenerateCommunicationRequest,
    llm_gateway: LLMGateway,
) -> OfficerCommunicationResponse:
    """Generate a multilingual citizen-safe communication draft from verified case records."""
    ensure_communication_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

    _check_officer_access(db, user=user, grievance=grievance)

    ctx_dict, verified_facts, total_redactions = _build_verified_citizen_context(
        db, grievance=grievance
    )
    db.rollback()

    correlation_id = get_correlation_id()
    rendered = default_prompt_registry.render(
        "communication.citizen_update",
        version="v1",
        variables={
            "target_language": payload.language.value,
            "communication_type": payload.communication_type.value,
            "verified_case_context": json.dumps(ctx_dict, ensure_ascii=False)[:9800],
        },
    )
    exec_meta = AgentExecutionMetadata(
        agent_name=AuditAgentName.RAG_AGENT,
        correlation_id=correlation_id,
        grievance_id=grievance_id,
        prompt_id=rendered.metadata.prompt_id,
        prompt_version=rendered.metadata.version,
        redaction_mode=redact_grievance_text(
            "x",
            policy_sensitive=bool(grievance.policy_sensitive),
            policy_identity_hiding=bool(grievance.policy_identity_hiding),
        ).summary.mode,
    )

    ai_provider: str | None = None
    ai_model_name: str | None = None
    fallback_used = False
    ai_resp = None

    try:
        ai_resp = llm_gateway.execute_structured(
            AIRequest(
                system_instruction=rendered.system_instruction,
                user_content=rendered.user_content,
                output_schema=CommunicationDraftModelOutput,
                execution=exec_meta,
            )
        )
        assert isinstance(ai_resp.output, CommunicationDraftModelOutput)
        draft_text = ai_resp.output.draft_message
        ai_provider = ai_resp.model.provider.value
        ai_model_name = ai_resp.model.resolved_model
    except AIGatewayError as exc:
        record_gateway_failure_audit(
            db,
            execution=exec_meta,
            model_name=llm_gateway.config.default_model,
            provider=llm_gateway.provider.provider_name,
            error=exc,
            latency_ms=0,
            redactions_applied=total_redactions,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance_id,
            raise_on_audit_failure=False,
        )
        fallback_used = True
        approved_action = (
            str(ctx_dict["approved_recommendation_action"])
            if ctx_dict.get("approved_recommendation_action")
            else None
        )
        draft_text = _build_deterministic_fallback_draft(
            grievance=grievance,
            communication_type=payload.communication_type,
            language=payload.language,
            approved_action=approved_action,
        )

    initial_status = (
        CommunicationStatus.PENDING_REVIEW.value
        if payload.submit_for_review
        else CommunicationStatus.DRAFT.value
    )
    now = utc_now()
    comm = CitizenCommunication(
        grievance_id=grievance_id,
        communication_type=payload.communication_type.value,
        language=payload.language.value,
        draft_content=draft_text,
        final_content=None,
        source_context_json=ctx_dict,
        verified_facts_json=verified_facts,
        ai_provider=ai_provider,
        ai_model_name=ai_model_name,
        prompt_id=rendered.metadata.prompt_id,
        prompt_version=rendered.metadata.version,
        fallback_used=fallback_used,
        status=initial_status,
        delivery_status=CommunicationDeliveryStatus.NOT_SENT.value,
        created_by_user_id=user.user_id,
        created_at=now,
        updated_at=now,
    )

    with _lock_ctx(db):
        db.add(comm)
        db.flush()

        if ai_resp is not None:
            add_gateway_success_audit(
                db,
                response=ai_resp,
                redactions_applied=total_redactions,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=grievance_id,
            )

        add_success_audit(
            db,
            action=AI_COMMUNICATION_GENERATED_ACTION,
            actor_type=_actor_type(user),
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance_id,
            correlation_id=correlation_id,
            metadata=AiCommunicationGeneratedMetadata(
                agent_name=AuditAgentName.RAG_AGENT.value,
                communication_type=payload.communication_type,
                language=payload.language,
                status=CommunicationStatus(initial_status),
                fallback_used=fallback_used,
                model_name=ai_model_name,
                outcome_reason="deterministic_fallback" if fallback_used else "generated",
            ),
        )
        db.commit()
        db.refresh(comm)

    return _to_officer_response(comm)


def list_officer_communications(
    db: Session,
    *,
    user: User,
    grievance_id: str,
) -> list[OfficerCommunicationResponse]:
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_officer_access(db, user=user, grievance=grievance)

    rows = list(
        db.scalars(
            select(CitizenCommunication)
            .where(CitizenCommunication.grievance_id == grievance_id)
            .order_by(CitizenCommunication.created_at.desc())
        ).all()
    )
    return [_to_officer_response(r) for r in rows]


def get_officer_communication_detail(
    db: Session,
    *,
    user: User,
    communication_id: str,
) -> OfficerCommunicationResponse:
    comm = db.get(CitizenCommunication, communication_id)
    if comm is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Communication not found.")
    grievance = db.get(Grievance, comm.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_officer_access(db, user=user, grievance=grievance)
    return _to_officer_response(comm)


def edit_communication_draft(
    db: Session,
    *,
    user: User,
    communication_id: str,
    payload: EditCommunicationDraftRequest,
) -> OfficerCommunicationResponse:
    ensure_communication_audit_schemas_registered()
    correlation_id = get_correlation_id()

    with _lock_ctx(db):
        locked_users = _lock_users(db, [user.user_id])
        acting_user = locked_users.get(user.user_id)
        if acting_user is None or not acting_user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user.")

        comm = db.get(CitizenCommunication, communication_id)
        if comm is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Communication not found.")
        grievance = db.get(Grievance, comm.grievance_id)
        if grievance is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

        _check_officer_access(db, user=acting_user, grievance=grievance)

        if comm.status not in {
            CommunicationStatus.DRAFT.value,
            CommunicationStatus.NEEDS_REVISION.value,
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot edit communication in status '{comm.status}'.",
            )

        comm.draft_content = payload.draft_content
        if payload.language is not None:
            comm.language = payload.language.value
        comm.updated_at = utc_now()

        add_success_audit(
            db,
            action=COMMUNICATION_DRAFT_EDITED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=comm.grievance_id,
            correlation_id=correlation_id,
            metadata=CommunicationDraftEditedMetadata(
                status=CommunicationStatus(comm.status),
                language=CommunicationLanguage(comm.language),
                outcome_reason="draft_updated",
            ),
        )
        db.commit()
        db.refresh(comm)

    return _to_officer_response(comm)


def submit_communication_for_review(
    db: Session,
    *,
    user: User,
    communication_id: str,
    payload: SubmitCommunicationReviewRequest,
) -> OfficerCommunicationResponse:
    ensure_communication_audit_schemas_registered()
    correlation_id = get_correlation_id()

    with _lock_ctx(db):
        locked_users = _lock_users(db, [user.user_id])
        acting_user = locked_users.get(user.user_id)
        if acting_user is None or not acting_user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user.")

        comm = db.get(CitizenCommunication, communication_id)
        if comm is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Communication not found.")
        grievance = db.get(Grievance, comm.grievance_id)
        if grievance is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

        _check_officer_access(db, user=acting_user, grievance=grievance)

        prev_status = comm.status
        target = CommunicationStatus.PENDING_REVIEW.value
        if target not in _ALLOWED_COMM_TRANSITIONS.get(prev_status, frozenset()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot submit communication from status '{prev_status}' to '{target}'.",
            )

        comm.status = target
        if payload.note:
            comm.review_comment = payload.note.strip() or comm.review_comment
        comm.updated_at = utc_now()

        add_success_audit(
            db,
            action=COMMUNICATION_SUBMITTED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=comm.grievance_id,
            correlation_id=correlation_id,
            metadata=CommunicationSubmittedMetadata(
                from_status=CommunicationStatus(prev_status),
                to_status=CommunicationStatus(target),
                outcome_reason="submitted_for_review",
            ),
        )
        db.commit()
        db.refresh(comm)

    return _to_officer_response(comm)


def review_communication(
    db: Session,
    *,
    user: User,
    communication_id: str,
    payload: ReviewCommunicationRequest,
) -> OfficerCommunicationResponse:
    ensure_communication_audit_schemas_registered()
    correlation_id = get_correlation_id()

    with _lock_ctx(db):
        locked_users = _lock_users(db, [user.user_id])
        acting_user = locked_users.get(user.user_id)
        if acting_user is None or not acting_user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user.")

        comm = db.get(CitizenCommunication, communication_id)
        if comm is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Communication not found.")
        grievance = db.get(Grievance, comm.grievance_id)
        if grievance is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

        _check_officer_access(db, user=acting_user, grievance=grievance)

        prev_status = comm.status
        target = payload.decision
        if target not in _ALLOWED_COMM_TRANSITIONS.get(prev_status, frozenset()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot review communication in status '{prev_status}' -> '{target}'.",
            )

        now = utc_now()
        comm.status = target
        comm.reviewed_by_user_id = acting_user.user_id
        comm.review_comment = payload.review_comment
        if target == CommunicationStatus.APPROVED.value:
            # Freeze approved citizen-facing text at approval time
            comm.final_content = comm.draft_content
            comm.approved_at = now
        comm.updated_at = now

        reason_map = {
            "APPROVED": "approved",
            "REJECTED": "rejected",
            "NEEDS_REVISION": "needs_revision",
        }
        add_success_audit(
            db,
            action=COMMUNICATION_REVIEWED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=comm.grievance_id,
            correlation_id=correlation_id,
            metadata=CommunicationReviewedMetadata(
                from_status=CommunicationStatus(prev_status),
                decision=CommunicationStatus(target),
                has_comment=bool(payload.review_comment),
                outcome_reason=reason_map[target],  # type: ignore[arg-type]
            ),
        )
        db.commit()
        db.refresh(comm)

    return _to_officer_response(comm)


def send_approved_communication(
    db: Session,
    *,
    user: User,
    communication_id: str,
    delivery_provider: CommunicationDeliveryProvider | None = None,
) -> OfficerCommunicationResponse:
    """Queue and dispatch an APPROVED (or retry FAILED) communication via the delivery provider."""
    ensure_communication_audit_schemas_registered()
    correlation_id = get_correlation_id()
    provider = delivery_provider or get_communication_delivery_provider(settings)

    with _lock_ctx(db):
        locked_users = _lock_users(db, [user.user_id])
        acting_user = locked_users.get(user.user_id)
        if acting_user is None or not acting_user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user.")

        comm = db.get(CitizenCommunication, communication_id)
        if comm is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Communication not found.")
        grievance = db.get(Grievance, comm.grievance_id)
        if grievance is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

        _check_officer_access(db, user=acting_user, grievance=grievance)

        if CommunicationStatus.QUEUED.value not in _ALLOWED_COMM_TRANSITIONS.get(
            comm.status, frozenset()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Only APPROVED or FAILED communications can be sent (current status: '{comm.status}').",
            )
        if not comm.final_content or comm.approved_at is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approved final_content is required before sending.",
            )

        now = utc_now()
        comm.status = CommunicationStatus.QUEUED.value
        comm.delivery_status = CommunicationDeliveryStatus.QUEUED.value
        comm.queued_at = now
        comm.delivery_provider = provider.provider_name
        comm.delivery_error_sanitized = None
        db.flush()

        try:
            result = provider.send_message(
                communication_id=comm.communication_id,
                grievance_id=comm.grievance_id,
                language=comm.language,
                message_content=comm.final_content,
            )
        except Exception as exc:
            comm.status = CommunicationStatus.FAILED.value
            comm.delivery_status = CommunicationDeliveryStatus.FAILED.value
            comm.delivery_error_sanitized = sanitize_error_message(
                str(exc), fallback="Delivery provider error"
            )
            comm.updated_at = utc_now()
            outcome = AuditOutcome.FAILURE
            reason: str = "delivery_failed"
        else:
            if result.success:
                comm.status = CommunicationStatus.SENT.value
                comm.delivery_status = result.delivery_status.value
                comm.delivery_reference_id = result.reference_id
                comm.delivered_at = utc_now()
                comm.updated_at = comm.delivered_at
                outcome = AuditOutcome.SUCCESS
                reason = (
                    "mock_delivered"
                    if result.delivery_status == CommunicationDeliveryStatus.MOCK_DELIVERED
                    else "delivered"
                )
            else:
                comm.status = CommunicationStatus.FAILED.value
                comm.delivery_status = CommunicationDeliveryStatus.FAILED.value
                comm.delivery_error_sanitized = sanitize_error_message(
                    result.error_sanitized, fallback="Delivery failed"
                )
                comm.updated_at = utc_now()
                outcome = AuditOutcome.FAILURE
                reason = "delivery_failed"

        db.add(
            build_audit_log_entry(
                action=COMMUNICATION_SEND_ATTEMPTED_ACTION,
                actor_type=_actor_type(acting_user),
                actor_user_id=acting_user.user_id,
                resource_type=AuditResourceType.GRIEVANCE,
                resource_id=comm.grievance_id,
                outcome=outcome,
                correlation_id=correlation_id,
                metadata=CommunicationSendAttemptedMetadata(
                    delivery_provider=provider.provider_name,
                    delivery_status=CommunicationDeliveryStatus(comm.delivery_status),
                    final_status=CommunicationStatus(comm.status),
                    outcome_reason=reason,  # type: ignore[arg-type]
                ),
            )
        )
        db.commit()
        db.refresh(comm)

    return _to_officer_response(comm)


def list_citizen_visible_communications(
    db: Session,
    *,
    citizen: User,
    grievance_id: str,
) -> CitizenCommunicationListResponse:
    """Return ONLY approved/queued/sent communications for the authenticated citizen's own grievance."""
    ensure_communication_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

    if citizen.role != UserRole.CITIZEN.value or grievance.citizen_user_id != citizen.user_id:
        record_business_failure_audit(
            db,
            action=COMMUNICATION_ACCESS_DENIED_ACTION,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=grievance_id,
            outcome=AuditOutcome.DENIED,
            correlation_id=get_correlation_id(),
            metadata=CommunicationAccessDeniedMetadata(
                actor_role=citizen.role,
                department_id=grievance.department_id,
                outcome_reason="ownership_denied",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only view communications for your own grievance.",
        )

    rows = list(
        db.scalars(
            select(CitizenCommunication)
            .where(
                CitizenCommunication.grievance_id == grievance_id,
                CitizenCommunication.status.in_(tuple(_CITIZEN_VISIBLE_STATUSES)),
            )
            .order_by(CitizenCommunication.created_at.desc())
        ).all()
    )

    items = [
        CitizenCommunicationPublicResponse(
            communication_id=r.communication_id,
            grievance_id=r.grievance_id,
            communication_type=CommunicationType(r.communication_type),
            language=CommunicationLanguage(r.language),
            message_content=r.final_content or "",
            status=CommunicationStatus(r.status),
            delivery_status=CommunicationDeliveryStatus(r.delivery_status),
            approved_at=r.approved_at or r.created_at,
            delivered_at=r.delivered_at,
            created_at=r.created_at,
        )
        for r in rows
        if r.final_content is not None and r.approved_at is not None
    ]
    return CitizenCommunicationListResponse(
        grievance_id=grievance.grievance_id,
        grievance_status=grievance.status,
        items=items,
        total=len(items),
    )
