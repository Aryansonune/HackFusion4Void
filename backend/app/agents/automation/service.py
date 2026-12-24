"""Phase 4.13 Controlled Workflow Automation service with strict RBAC & HITL gates."""

from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.agents.automation.audit import (
    AUTOMATION_ACCESS_DENIED_ACTION,
    AUTOMATION_PROPOSAL_CREATED_ACTION,
    AUTOMATION_PROPOSAL_EXECUTED_ACTION,
    AUTOMATION_PROPOSAL_FAILED_ACTION,
    AUTOMATION_PROPOSAL_REVIEWED_ACTION,
    AUTOMATION_RULES_EVALUATED_ACTION,
    AUTOMATION_TASK_CREATED_ACTION,
    AutomationAccessDeniedMetadata,
    AutomationProposalCreatedMetadata,
    AutomationProposalExecutedMetadata,
    AutomationProposalFailedMetadata,
    AutomationProposalReviewedMetadata,
    AutomationRulesEvaluatedMetadata,
    AutomationTaskCreatedMetadata,
    ensure_automation_audit_schemas_registered,
)
from app.agents.automation.rules import (
    AutomationGrievanceFacts,
    evaluate_automation_rules,
)
from app.ai.sla_engine import calculate_sla_status
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import AuditActorType, AuditOutcome, AuditResourceType
from app.models.automation import (
    ActionProposalStatus,
    AutomationActionProposal,
    AutomationActionType,
    AutomationExecutionEvent,
    AutomationTask,
    AutomationTaskStatus,
    AutomationTaskType,
)
from app.models.communication import CitizenCommunication, CommunicationStatus
from app.models.grievance import Grievance
from app.models.grievance_assignment import GrievanceAssignment
from app.models.resolution_recommendation import (
    RecommendationStatus,
    ResolutionRecommendation,
)
from app.models.user import User, UserRole
from app.schemas.automation import (
    AutomationExecutionEventResponse,
    AutomationHistoryResponse,
    AutomationProposalResponse,
    AutomationTaskResponse,
    CreateTaskProposalRequest,
    EvaluateRulesRequest,
    ReviewProposalRequest,
    RuleEvaluationMatchResponse,
    RuleEvaluationResponse,
)
from app.services.audit_service import add_success_audit, record_business_failure_audit

_TERMINAL_GRIEVANCE_STATUSES = frozenset({"RESOLVED", "CLOSED", "REJECTED"})


def _actor_type(user: User) -> AuditActorType:
    if user.role == UserRole.ADMIN.value:
        return AuditActorType.ADMIN
    return AuditActorType.OFFICER


def _is_sensitive(grievance: Grievance) -> bool:
    return bool(grievance.policy_sensitive or grievance.policy_identity_hiding)


def _record_access_denied(
    db: Session,
    *,
    user: User,
    grievance_id: str | None,
    department_id: str | None,
    reason: str,
) -> None:
    ensure_automation_audit_schemas_registered()
    record_business_failure_audit(
        db,
        action=AUTOMATION_ACCESS_DENIED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=grievance_id,
        outcome=AuditOutcome.DENIED,
        correlation_id=get_correlation_id(),
        metadata=AutomationAccessDeniedMetadata(
            actor_role=user.role,
            department_id=department_id,
            outcome_reason=reason,  # type: ignore[arg-type]
        ),
    )


def _check_grievance_access(db: Session, *, user: User, grievance: Grievance) -> None:
    if user.role not in {UserRole.OFFICER.value, UserRole.ADMIN.value}:
        _record_access_denied(
            db,
            user=user,
            grievance_id=grievance.grievance_id,
            department_id=grievance.department_id,
            reason="role_not_authorized",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only OFFICER or ADMIN users may access workflow automation.",
        )
    if user.role == UserRole.OFFICER.value and user.department_id != grievance.department_id:
        _record_access_denied(
            db,
            user=user,
            grievance_id=grievance.grievance_id,
            department_id=grievance.department_id,
            reason="cross_department_denied",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Officers may only access automation within their assigned department.",
        )
    if _is_sensitive(grievance) and not (
        user.role == UserRole.ADMIN.value or user.can_handle_sensitive
    ):
        _record_access_denied(
            db,
            user=user,
            grievance_id=grievance.grievance_id,
            department_id=grievance.department_id,
            reason="sensitive_clearance_required",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sensitive grievance clearance is required for this automation action.",
        )


def _to_task_response(row: AutomationTask) -> AutomationTaskResponse:
    return AutomationTaskResponse(
        task_id=row.task_id,
        grievance_id=row.grievance_id,
        department_id=row.department_id,
        assigned_officer_user_id=row.assigned_officer_user_id,
        is_sensitive=bool(row.is_sensitive),
        task_type=AutomationTaskType(row.task_type),
        rule_id=row.rule_id,
        rule_version=row.rule_version,
        explanation=row.explanation,
        priority=row.priority,
        status=AutomationTaskStatus(row.status),
        due_at=row.due_at,
        idempotency_key=row.idempotency_key,
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        completed_at=row.completed_at,
    )


def _to_proposal_response(row: AutomationActionProposal) -> AutomationProposalResponse:
    return AutomationProposalResponse(
        proposal_id=row.proposal_id,
        grievance_id=row.grievance_id,
        department_id=row.department_id,
        is_sensitive=bool(row.is_sensitive),
        action_type=AutomationActionType(row.action_type),
        rule_id=row.rule_id,
        rule_version=row.rule_version,
        reason=row.reason,
        context=dict(row.context_json or {}),
        requires_approval=bool(row.requires_approval),
        status=ActionProposalStatus(row.status),
        idempotency_key=row.idempotency_key,
        proposed_by_user_id=row.proposed_by_user_id,
        reviewed_by_user_id=row.reviewed_by_user_id,
        review_comment=row.review_comment,
        reviewed_at=row.reviewed_at,
        executed_by_user_id=row.executed_by_user_id,
        executed_at=row.executed_at,
        execution_outcome=row.execution_outcome,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _record_event(
    db: Session,
    *,
    grievance: Grievance,
    user: User,
    event_type: str,
    summary: str,
    rule_id: str | None = None,
    rule_version: str | None = None,
    proposal_id: str | None = None,
    task_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        AutomationExecutionEvent(
            event_id=str(uuid.uuid4()),
            grievance_id=grievance.grievance_id,
            department_id=grievance.department_id,
            is_sensitive=_is_sensitive(grievance),
            event_type=event_type,
            rule_id=rule_id,
            rule_version=rule_version,
            proposal_id=proposal_id,
            task_id=task_id,
            actor_user_id=user.user_id,
            summary=summary[:500],
            metadata_json=metadata or {},
            correlation_id=get_correlation_id(),
            created_at=utc_now(),
        )
    )


def evaluate_grievance_automation(
    db: Session,
    *,
    user: User,
    grievance_id: str,
    payload: EvaluateRulesRequest,
) -> RuleEvaluationResponse:
    """Evaluate deterministic rules and idempotently persist tasks & approval proposals."""
    ensure_automation_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_grievance_access(db, user=user, grievance=grievance)

    sla_assessment = None
    if grievance.created_at and grievance.sla_due_at:
        sla_assessment = calculate_sla_status(
            created_at=grievance.created_at,
            sla_due_at=grievance.sla_due_at,
            policy_sla_days=grievance.policy_sla_days,
        )

    active_assignment = db.execute(
        select(GrievanceAssignment)
        .where(
            GrievanceAssignment.grievance_id == grievance_id,
            GrievanceAssignment.is_active.is_(True),
        )
        .limit(1)
    ).scalar_one_or_none()

    latest_rec = db.execute(
        select(ResolutionRecommendation)
        .where(ResolutionRecommendation.grievance_id == grievance_id)
        .order_by(desc(ResolutionRecommendation.created_at))
        .limit(1)
    ).scalar_one_or_none()

    latest_comm = db.execute(
        select(CitizenCommunication)
        .where(CitizenCommunication.grievance_id == grievance_id)
        .order_by(desc(CitizenCommunication.created_at))
        .limit(1)
    ).scalar_one_or_none()

    facts = AutomationGrievanceFacts(
        grievance_id=grievance.grievance_id,
        department_id=grievance.department_id,
        status=grievance.status,
        sla_due_at=grievance.sla_due_at,
        sla_assessment=sla_assessment,
        has_active_assignment=active_assignment is not None,
        has_pending_recommendation=(
            latest_rec is not None
            and latest_rec.status
            in {RecommendationStatus.DRAFT.value, RecommendationStatus.PENDING_REVIEW.value}
        ),
        has_insufficient_evidence=(
            latest_rec is not None and bool(latest_rec.insufficient_evidence)
        ),
        has_pending_communication=(
            latest_comm is not None
            and latest_comm.status
            in {CommunicationStatus.DRAFT.value, CommunicationStatus.PENDING_REVIEW.value}
        ),
    )

    matches = evaluate_automation_rules(facts)
    created_tasks: list[AutomationTask] = []
    created_proposals: list[AutomationActionProposal] = []

    for match in matches:
        rule = match.rule
        if payload.create_tasks:
            task_idem = f"task:{match.idempotency_key}"
            existing_task = db.execute(
                select(AutomationTask).where(AutomationTask.idempotency_key == task_idem)
            ).scalar_one_or_none()
            if existing_task is None:
                task = AutomationTask(
                    task_id=str(uuid.uuid4()),
                    grievance_id=grievance.grievance_id,
                    department_id=grievance.department_id,
                    assigned_officer_user_id=(
                        active_assignment.officer_user_id if active_assignment else None
                    ),
                    is_sensitive=_is_sensitive(grievance),
                    task_type=rule.task_type.value,
                    rule_id=rule.rule_id,
                    rule_version=rule.version,
                    explanation=match.reason[:500],
                    priority=rule.priority,
                    status=AutomationTaskStatus.OPEN.value,
                    due_at=grievance.sla_due_at,
                    idempotency_key=task_idem,
                    created_by_user_id=user.user_id,
                )
                db.add(task)
                db.flush()
                created_tasks.append(task)
                _record_event(
                    db,
                    grievance=grievance,
                    user=user,
                    event_type="TASK_CREATED",
                    summary=f"Created {rule.task_type.value} task via {rule.rule_id}.",
                    rule_id=rule.rule_id,
                    rule_version=rule.version,
                    task_id=task.task_id,
                    metadata={"priority": rule.priority},
                )
                add_success_audit(
                    db,
                    action=AUTOMATION_TASK_CREATED_ACTION,
                    actor_type=_actor_type(user),
                    actor_user_id=user.user_id,
                    resource_type=AuditResourceType.WORKFLOW,
                    resource_id=task.task_id,
                    correlation_id=get_correlation_id(),
                    metadata=AutomationTaskCreatedMetadata(
                        rule_id=rule.rule_id,
                        rule_version=rule.version,
                        priority=rule.priority,
                        outcome_reason="task_created",
                    ),
                )

        if payload.create_proposals:
            prop_idem = f"proposal:{match.idempotency_key}"
            existing_prop = db.execute(
                select(AutomationActionProposal).where(
                    AutomationActionProposal.idempotency_key == prop_idem
                )
            ).scalar_one_or_none()
            if existing_prop is None:
                prop = AutomationActionProposal(
                    proposal_id=str(uuid.uuid4()),
                    grievance_id=grievance.grievance_id,
                    department_id=grievance.department_id,
                    is_sensitive=_is_sensitive(grievance),
                    action_type=rule.action_type.value,
                    rule_id=rule.rule_id,
                    rule_version=rule.version,
                    reason=match.reason[:500],
                    context_json=match.context,
                    requires_approval=rule.requires_approval,
                    status=ActionProposalStatus.PROPOSED.value,
                    idempotency_key=prop_idem,
                    proposed_by_user_id=user.user_id,
                )
                db.add(prop)
                db.flush()
                created_proposals.append(prop)
                _record_event(
                    db,
                    grievance=grievance,
                    user=user,
                    event_type="PROPOSAL_CREATED",
                    summary=f"Proposed {rule.action_type.value} via {rule.rule_id} (approval required).",
                    rule_id=rule.rule_id,
                    rule_version=rule.version,
                    proposal_id=prop.proposal_id,
                    metadata=match.context,
                )
                add_success_audit(
                    db,
                    action=AUTOMATION_PROPOSAL_CREATED_ACTION,
                    actor_type=_actor_type(user),
                    actor_user_id=user.user_id,
                    resource_type=AuditResourceType.WORKFLOW,
                    resource_id=prop.proposal_id,
                    correlation_id=get_correlation_id(),
                    metadata=AutomationProposalCreatedMetadata(
                        action_type=rule.action_type,
                        rule_id=rule.rule_id,
                        rule_version=rule.version,
                        requires_approval=rule.requires_approval,
                        outcome_reason="proposal_created",
                    ),
                )

    _record_event(
        db,
        grievance=grievance,
        user=user,
        event_type="RULE_EVALUATED",
        summary=f"Evaluated deterministic rules: {len(matches)} matched.",
        metadata={
            "matched": len(matches),
            "tasks_created": len(created_tasks),
            "proposals_created": len(created_proposals),
        },
    )
    add_success_audit(
        db,
        action=AUTOMATION_RULES_EVALUATED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=grievance.grievance_id,
        correlation_id=get_correlation_id(),
        metadata=AutomationRulesEvaluatedMetadata(
            department_id=grievance.department_id,
            matched_rules_count=len(matches),
            tasks_created_count=len(created_tasks),
            proposals_created_count=len(created_proposals),
            outcome_reason="evaluated",
        ),
    )
    db.commit()

    return RuleEvaluationResponse(
        grievance_id=grievance.grievance_id,
        matched_rules=[
            RuleEvaluationMatchResponse(
                rule_id=m.rule.rule_id,
                rule_version=m.rule.version,
                preconditions_summary=m.rule.preconditions_summary,
                priority=m.rule.priority,
                action_type=m.rule.action_type,
                task_type=m.rule.task_type,
                requires_approval=m.rule.requires_approval,
                reason=m.reason,
                idempotency_key=m.idempotency_key,
                context=m.context,
            )
            for m in matches
        ],
        tasks_created=len(created_tasks),
        proposals_created=len(created_proposals),
        tasks=[_to_task_response(t) for t in created_tasks],
        proposals=[_to_proposal_response(p) for p in created_proposals],
    )


def create_manual_action_proposal(
    db: Session,
    *,
    user: User,
    grievance_id: str,
    payload: CreateTaskProposalRequest,
) -> AutomationProposalResponse:
    """Create a bounded manual action proposal requiring human approval."""
    ensure_automation_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_grievance_access(db, user=user, grievance=grievance)

    idem = payload.idempotency_key or f"manual:{payload.action_type.value}:{grievance_id}:{uuid.uuid4()}"
    existing = db.execute(
        select(AutomationActionProposal).where(AutomationActionProposal.idempotency_key == idem)
    ).scalar_one_or_none()
    if existing is not None:
        return _to_proposal_response(existing)

    prop = AutomationActionProposal(
        proposal_id=str(uuid.uuid4()),
        grievance_id=grievance.grievance_id,
        department_id=grievance.department_id,
        is_sensitive=_is_sensitive(grievance),
        action_type=payload.action_type.value,
        rule_id="MANUAL_BOUNDED_PROPOSAL",
        rule_version="v1",
        reason=payload.reason,
        context_json={"task_type": payload.task_type.value, "priority": payload.priority},
        requires_approval=True,
        status=ActionProposalStatus.PROPOSED.value,
        idempotency_key=idem,
        proposed_by_user_id=user.user_id,
    )
    db.add(prop)
    db.flush()
    _record_event(
        db,
        grievance=grievance,
        user=user,
        event_type="PROPOSAL_CREATED",
        summary=f"Manual bounded proposal created ({payload.action_type.value}).",
        rule_id="MANUAL_BOUNDED_PROPOSAL",
        rule_version="v1",
        proposal_id=prop.proposal_id,
    )
    add_success_audit(
        db,
        action=AUTOMATION_PROPOSAL_CREATED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=prop.proposal_id,
        correlation_id=get_correlation_id(),
        metadata=AutomationProposalCreatedMetadata(
            action_type=payload.action_type,
            rule_id="MANUAL_BOUNDED_PROPOSAL",
            rule_version="v1",
            requires_approval=True,
            outcome_reason="proposal_created",
        ),
    )
    db.commit()
    db.refresh(prop)
    return _to_proposal_response(prop)


def list_automation_tasks(
    db: Session,
    *,
    user: User,
    grievance_id: str | None = None,
) -> list[AutomationTaskResponse]:
    ensure_automation_audit_schemas_registered()
    if user.role not in {UserRole.OFFICER.value, UserRole.ADMIN.value}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized.")
    stmt = select(AutomationTask).order_by(desc(AutomationTask.created_at))
    if grievance_id:
        grievance = db.get(Grievance, grievance_id)
        if grievance is None:
            raise HTTPException(status_code=404, detail="Grievance not found.")
        _check_grievance_access(db, user=user, grievance=grievance)
        stmt = stmt.where(AutomationTask.grievance_id == grievance_id)
    elif user.role == UserRole.OFFICER.value:
        stmt = stmt.where(AutomationTask.department_id == user.department_id)
        if not user.can_handle_sensitive:
            stmt = stmt.where(AutomationTask.is_sensitive.is_(False))
    rows = list(db.execute(stmt).scalars().all())
    return [_to_task_response(r) for r in rows]


def list_action_proposals(
    db: Session,
    *,
    user: User,
    grievance_id: str | None = None,
) -> list[AutomationProposalResponse]:
    ensure_automation_audit_schemas_registered()
    if user.role not in {UserRole.OFFICER.value, UserRole.ADMIN.value}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized.")
    stmt = select(AutomationActionProposal).order_by(desc(AutomationActionProposal.created_at))
    if grievance_id:
        grievance = db.get(Grievance, grievance_id)
        if grievance is None:
            raise HTTPException(status_code=404, detail="Grievance not found.")
        _check_grievance_access(db, user=user, grievance=grievance)
        stmt = stmt.where(AutomationActionProposal.grievance_id == grievance_id)
    elif user.role == UserRole.OFFICER.value:
        stmt = stmt.where(AutomationActionProposal.department_id == user.department_id)
        if not user.can_handle_sensitive:
            stmt = stmt.where(AutomationActionProposal.is_sensitive.is_(False))
    rows = list(db.execute(stmt).scalars().all())
    return [_to_proposal_response(r) for r in rows]


def review_action_proposal(
    db: Session,
    *,
    user: User,
    proposal_id: str,
    payload: ReviewProposalRequest,
) -> AutomationProposalResponse:
    """Approve or reject a PROPOSED action proposal."""
    ensure_automation_audit_schemas_registered()
    prop = db.get(AutomationActionProposal, proposal_id)
    if prop is None:
        raise HTTPException(status_code=404, detail="Action proposal not found.")
    grievance = db.get(Grievance, prop.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    _check_grievance_access(db, user=user, grievance=grievance)

    if prop.status != ActionProposalStatus.PROPOSED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Proposal cannot be reviewed from status '{prop.status}'.",
        )
    if payload.decision == "REJECTED" and not (payload.review_comment and payload.review_comment.strip()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A review_comment is required when rejecting an action proposal.",
        )

    now = utc_now()
    prop.status = payload.decision
    prop.reviewed_by_user_id = user.user_id
    prop.review_comment = payload.review_comment.strip() if payload.review_comment else None
    prop.reviewed_at = now
    prop.updated_at = now

    _record_event(
        db,
        grievance=grievance,
        user=user,
        event_type=f"PROPOSAL_{payload.decision}",
        summary=f"Proposal {prop.action_type} {payload.decision.lower()} by {user.role}.",
        rule_id=prop.rule_id,
        rule_version=prop.rule_version,
        proposal_id=prop.proposal_id,
    )
    add_success_audit(
        db,
        action=AUTOMATION_PROPOSAL_REVIEWED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=prop.proposal_id,
        correlation_id=get_correlation_id(),
        metadata=AutomationProposalReviewedMetadata(
            action_type=AutomationActionType(prop.action_type),
            decision=ActionProposalStatus(payload.decision),
            outcome_reason="approved" if payload.decision == "APPROVED" else "rejected",
        ),
    )
    db.commit()
    db.refresh(prop)
    return _to_proposal_response(prop)


def execute_approved_proposal(
    db: Session,
    *,
    user: User,
    proposal_id: str,
) -> AutomationProposalResponse:
    """Reauthorize user, validate grievance state, and execute an APPROVED proposal safely."""
    ensure_automation_audit_schemas_registered()
    prop = db.get(AutomationActionProposal, proposal_id)
    if prop is None:
        raise HTTPException(status_code=404, detail="Action proposal not found.")
    grievance = db.get(Grievance, prop.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    _check_grievance_access(db, user=user, grievance=grievance)

    if prop.status != ActionProposalStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Proposal must be APPROVED before execution (current status: '{prop.status}').",
        )

    if grievance.status in _TERMINAL_GRIEVANCE_STATUSES:
        prop.status = ActionProposalStatus.FAILED.value
        prop.execution_outcome = (
            f"Blocked: grievance is in terminal status '{grievance.status}'."
        )
        prop.updated_at = utc_now()
        _record_event(
            db,
            grievance=grievance,
            user=user,
            event_type="PROPOSAL_EXECUTION_FAILED",
            summary=prop.execution_outcome,
            rule_id=prop.rule_id,
            rule_version=prop.rule_version,
            proposal_id=prop.proposal_id,
        )
        db.commit()
        record_business_failure_audit(
            db,
            action=AUTOMATION_PROPOSAL_FAILED_ACTION,
            actor_type=_actor_type(user),
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.WORKFLOW,
            resource_id=prop.proposal_id,
            outcome=AuditOutcome.FAILURE,
            correlation_id=get_correlation_id(),
            metadata=AutomationProposalFailedMetadata(
                action_type=AutomationActionType(prop.action_type),
                error_code="TERMINAL_GRIEVANCE_STATUS",
                outcome_reason="execution_failed",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=prop.execution_outcome,
        )

    now = utc_now()
    action_type = AutomationActionType(prop.action_type)
    task_type_map = {
        AutomationActionType.CREATE_FOLLOW_UP_TASK: AutomationTaskType.SLA_FOLLOW_UP,
        AutomationActionType.RECOMMEND_ESCALATION: AutomationTaskType.ESCALATION_REVIEW,
        AutomationActionType.REQUEST_MISSING_EVIDENCE: AutomationTaskType.EVIDENCE_FOLLOW_UP,
        AutomationActionType.RECOMMEND_CITIZEN_UPDATE: AutomationTaskType.COMMUNICATION_REVIEW,
        AutomationActionType.PREPARE_WORKFLOW_CONTINUATION: AutomationTaskType.RECOMMENDATION_REVIEW,
        AutomationActionType.RECOMMEND_OFFICER_ASSIGNMENT: AutomationTaskType.SLA_FOLLOW_UP,
    }
    exec_task_idem = f"exec:{prop.proposal_id}"
    existing_exec_task = db.execute(
        select(AutomationTask).where(AutomationTask.idempotency_key == exec_task_idem)
    ).scalar_one_or_none()
    created_task_id: str | None = None
    if existing_exec_task is None:
        task = AutomationTask(
            task_id=str(uuid.uuid4()),
            grievance_id=grievance.grievance_id,
            department_id=grievance.department_id,
            is_sensitive=_is_sensitive(grievance),
            task_type=task_type_map[action_type].value,
            rule_id=prop.rule_id,
            rule_version=prop.rule_version,
            explanation=f"Executed approved proposal ({action_type.value}): {prop.reason}"[:500],
            priority=str((prop.context_json or {}).get("priority") or "HIGH"),
            status=AutomationTaskStatus.OPEN.value,
            due_at=grievance.sla_due_at,
            idempotency_key=exec_task_idem,
            created_by_user_id=user.user_id,
        )
        db.add(task)
        db.flush()
        created_task_id = task.task_id
    else:
        created_task_id = existing_exec_task.task_id

    prop.status = ActionProposalStatus.EXECUTED.value
    prop.executed_by_user_id = user.user_id
    prop.executed_at = now
    prop.execution_outcome = (
        f"Executed {action_type.value} safely (task_id={created_task_id}); "
        "grievance status unchanged."
    )
    prop.updated_at = now

    _record_event(
        db,
        grievance=grievance,
        user=user,
        event_type="PROPOSAL_EXECUTED",
        summary=prop.execution_outcome,
        rule_id=prop.rule_id,
        rule_version=prop.rule_version,
        proposal_id=prop.proposal_id,
        task_id=created_task_id,
    )
    add_success_audit(
        db,
        action=AUTOMATION_PROPOSAL_EXECUTED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=prop.proposal_id,
        correlation_id=get_correlation_id(),
        metadata=AutomationProposalExecutedMetadata(
            action_type=action_type,
            final_status=ActionProposalStatus.EXECUTED,
            outcome_reason="executed",
        ),
    )
    db.commit()
    db.refresh(prop)
    return _to_proposal_response(prop)


def get_automation_history(
    db: Session,
    *,
    user: User,
    grievance_id: str,
) -> AutomationHistoryResponse:
    ensure_automation_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    _check_grievance_access(db, user=user, grievance=grievance)

    events = list(
        db.execute(
            select(AutomationExecutionEvent)
            .where(AutomationExecutionEvent.grievance_id == grievance_id)
            .order_by(AutomationExecutionEvent.created_at.asc())
        )
        .scalars()
        .all()
    )
    return AutomationHistoryResponse(
        grievance_id=grievance_id,
        events=[
            AutomationExecutionEventResponse(
                event_id=e.event_id,
                grievance_id=e.grievance_id,
                event_type=e.event_type,
                rule_id=e.rule_id,
                rule_version=e.rule_version,
                proposal_id=e.proposal_id,
                task_id=e.task_id,
                actor_user_id=e.actor_user_id,
                summary=e.summary,
                metadata=dict(e.metadata_json or {}),
                correlation_id=e.correlation_id,
                created_at=e.created_at,
            )
            for e in events
        ],
    )
