"""Orchestration service managing LangGraph workflow lifecycle, RBAC, and persistence."""

from typing import Any
import uuid

from fastapi import HTTPException, status
from langgraph.types import Command
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents.orchestration.audit import (
    WORKFLOW_ACCESS_DENIED_ACTION,
    WORKFLOW_ORCHESTRATION_CANCELLED_ACTION,
    WORKFLOW_ORCHESTRATION_COMPLETED_ACTION,
    WORKFLOW_ORCHESTRATION_FAILED_ACTION,
    WORKFLOW_ORCHESTRATION_PAUSED_ACTION,
    WORKFLOW_ORCHESTRATION_RESUMED_ACTION,
    WORKFLOW_ORCHESTRATION_STARTED_ACTION,
    WorkflowAccessDeniedMetadata,
    WorkflowCancelledMetadata,
    WorkflowCompletedMetadata,
    WorkflowFailedMetadata,
    WorkflowPausedMetadata,
    WorkflowResumedMetadata,
    WorkflowStartedMetadata,
    ensure_workflow_audit_schemas_registered,
)
from app.agents.orchestration.checkpointer import DatabaseCheckpointSaver
from app.agents.orchestration.graph import build_grievance_orchestration_graph
from app.agents.orchestration.nodes import OrchestrationRuntime
from app.ai import LLMGateway, build_ai_config
from app.ai.embedding_service import EmbeddingService
from app.config import settings
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import (
    AuditActorType,
    AuditAgentName,
    AuditOutcome,
    AuditResourceType,
)
from app.models.grievance import Grievance
from app.models.user import User, UserRole
from app.models.workflow import (
    WorkflowRun,
    WorkflowStage,
    WorkflowStageEvent,
    WorkflowStageStatus,
    WorkflowStatus,
)
from app.schemas.workflow import (
    CancelWorkflowRequest,
    ResumeWorkflowRequest,
    StartWorkflowRequest,
    WorkflowHistoryResponse,
    WorkflowRunResponse,
    WorkflowStageEventResponse,
)
from app.services.audit_service import add_success_audit, record_business_failure_audit

_ACTIVE_WORKFLOW_STATUSES = {
    WorkflowStatus.RUNNING.value,
    WorkflowStatus.WAITING_FOR_REVIEW.value,
}


def get_orchestration_llm_gateway() -> LLMGateway:
    """Dependency factory providing the shared Phase 4.1 LLMGateway."""
    return LLMGateway(config=build_ai_config(settings))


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
    ensure_workflow_audit_schemas_registered()
    record_business_failure_audit(
        db,
        action=WORKFLOW_ACCESS_DENIED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=grievance_id,
        outcome=AuditOutcome.DENIED,
        correlation_id=get_correlation_id(),
        metadata=WorkflowAccessDeniedMetadata(
            actor_role=user.role,
            department_id=department_id,
            outcome_reason=reason,  # type: ignore[arg-type]
        ),
    )


def _check_workflow_grievance_access(
    db: Session,
    *,
    user: User,
    grievance: Grievance,
) -> None:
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
            detail="Only OFFICER or ADMIN users may access grievance workflows.",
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
            detail="Officers may only access workflows within their assigned department.",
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
            detail="Sensitive grievance clearance is required for this workflow.",
        )


def _to_run_response(run: WorkflowRun) -> WorkflowRunResponse:
    snapshot = dict(run.state_snapshot_json or {})
    return WorkflowRunResponse(
        workflow_run_id=run.workflow_run_id,
        grievance_id=run.grievance_id,
        initiated_by_user_id=run.initiated_by_user_id,
        department_id=run.department_id,
        is_sensitive=bool(run.is_sensitive),
        workflow_status=run.workflow_status,
        current_stage=run.current_stage,
        pending_human_approval=run.pending_human_approval,
        completed_stages=list(run.completed_stages_json or []),
        warnings=list(snapshot.get("warnings") or []),
        failed_stage=run.failed_stage,
        retry_count=int(run.retry_count or 0),
        error_code=run.error_code,
        safe_error_message=run.safe_error_message,
        recommendation_id=run.recommendation_id,
        communication_id=run.communication_id,
        state_snapshot=snapshot,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
        cancelled_at=run.cancelled_at,
        grievance_resolved_by_workflow=False,
    )


def _make_session_factory(db: Session):
    bind = db.get_bind()
    return sessionmaker(bind=bind, expire_on_commit=False, future=True)


def _apply_graph_output_to_run(
    db: Session,
    *,
    run: WorkflowRun,
    result: dict[str, Any],
    acting_user: User,
) -> WorkflowRun:
    interrupts = result.get("__interrupt__") or []
    rec_info = result.get("recommendation_result") or {}
    comm_info = result.get("communication_draft_result") or {}
    warnings = list(result.get("warnings") or [])

    run.completed_stages_json = list(result.get("completed_stages") or [])
    run.retry_count = int(result.get("retry_count") or 0)
    run.recommendation_id = rec_info.get("recommendation_id") or run.recommendation_id
    run.communication_id = comm_info.get("communication_id") or run.communication_id
    run.state_snapshot_json = {
        "grievance_context": result.get("grievance_context") or {},
        "triage_result": result.get("triage_result"),
        "duplicate_result": result.get("duplicate_result"),
        "retrieval_result": result.get("retrieval_result"),
        "investigation_context": result.get("investigation_context"),
        "recommendation_result": rec_info or None,
        "communication_draft_result": comm_info or None,
        "approval_decisions": result.get("approval_decisions") or {},
        "warnings": warnings,
    }
    run.updated_at = utc_now()

    if interrupts:
        first_interrupt = interrupts[0]
        payload = getattr(first_interrupt, "value", first_interrupt)
        gate = (
            payload.get("gate")
            if isinstance(payload, dict)
            else "HUMAN_REVIEW_REQUIRED"
        )
        run.workflow_status = WorkflowStatus.WAITING_FOR_REVIEW.value
        run.pending_human_approval = str(gate)
        run.current_stage = str(result.get("current_stage") or run.current_stage)
        add_success_audit(
            db,
            action=WORKFLOW_ORCHESTRATION_PAUSED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.WORKFLOW,
            resource_id=run.workflow_run_id,
            correlation_id=get_correlation_id(),
            metadata=WorkflowPausedMetadata(
                agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR,
                pending_human_approval=str(gate),
                current_stage=run.current_stage,
                outcome_reason="human_approval_required",
            ),
        )
    elif result.get("failed_stage"):
        run.workflow_status = WorkflowStatus.FAILED.value
        run.failed_stage = str(result.get("failed_stage"))
        run.current_stage = run.failed_stage
        run.error_code = str(result.get("error_code") or "STAGE_FAILED")
        run.safe_error_message = str(result.get("safe_error_message") or "Workflow failed.")
        run.pending_human_approval = None
        db.commit()
        record_business_failure_audit(
            db,
            action=WORKFLOW_ORCHESTRATION_FAILED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.WORKFLOW,
            resource_id=run.workflow_run_id,
            outcome=AuditOutcome.FAILURE,
            correlation_id=get_correlation_id(),
            metadata=WorkflowFailedMetadata(
                agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR,
                failed_stage=run.failed_stage,
                error_code=run.error_code,
                outcome_reason="stage_failed",
            ),
        )
    else:
        final_status = str(result.get("workflow_status") or WorkflowStatus.COMPLETED.value)
        run.workflow_status = final_status
        run.current_stage = WorkflowStage.COMPLETION.value
        run.pending_human_approval = None
        run.completed_at = utc_now()
        add_success_audit(
            db,
            action=WORKFLOW_ORCHESTRATION_COMPLETED_ACTION,
            actor_type=_actor_type(acting_user),
            actor_user_id=acting_user.user_id,
            resource_type=AuditResourceType.WORKFLOW,
            resource_id=run.workflow_run_id,
            correlation_id=get_correlation_id(),
            metadata=WorkflowCompletedMetadata(
                agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR,
                workflow_status=WorkflowStatus(final_status),
                warnings_count=len(warnings),
                outcome_reason=(
                    "completed_with_warnings" if warnings else "completed"
                ),
            ),
        )
    return run


def start_grievance_workflow(
    db: Session,
    *,
    user: User,
    grievance_id: str,
    payload: StartWorkflowRequest,
    llm_gateway: LLMGateway,
    embedding_service: EmbeddingService | None = None,
) -> WorkflowRunResponse:
    """Validate authorization, enforce idempotency, and start LangGraph orchestration."""
    ensure_workflow_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

    _check_workflow_grievance_access(db, user=user, grievance=grievance)

    if payload.idempotency_key:
        existing_idem = db.execute(
            select(WorkflowRun)
            .where(
                WorkflowRun.grievance_id == grievance_id,
                WorkflowRun.idempotency_key == payload.idempotency_key,
            )
            .order_by(desc(WorkflowRun.created_at))
            .limit(1)
        ).scalar_one_or_none()
        if existing_idem is not None:
            return _to_run_response(existing_idem)

    active_run = db.execute(
        select(WorkflowRun)
        .where(
            WorkflowRun.grievance_id == grievance_id,
            WorkflowRun.workflow_status.in_(_ACTIVE_WORKFLOW_STATUSES),
        )
        .order_by(desc(WorkflowRun.created_at))
        .limit(1)
    ).scalar_one_or_none()
    if active_run is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"An active workflow ({active_run.workflow_run_id}, status="
                f"{active_run.workflow_status}) already exists for this grievance."
            ),
        )

    workflow_run_id = str(uuid.uuid4())
    run = WorkflowRun(
        workflow_run_id=workflow_run_id,
        grievance_id=grievance_id,
        initiated_by_user_id=user.user_id,
        department_id=grievance.department_id,
        is_sensitive=_is_sensitive(grievance),
        workflow_status=WorkflowStatus.RUNNING.value,
        current_stage=WorkflowStage.INITIALIZE.value,
        completed_stages_json=[],
        idempotency_key=payload.idempotency_key,
        correlation_id=get_correlation_id(),
        state_snapshot_json={},
    )
    db.add(run)
    add_success_audit(
        db,
        action=WORKFLOW_ORCHESTRATION_STARTED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=workflow_run_id,
        correlation_id=get_correlation_id(),
        metadata=WorkflowStartedMetadata(
            agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR,
            department_id=grievance.department_id,
            workflow_status=WorkflowStatus.RUNNING,
            outcome_reason="started",
        ),
    )
    db.commit()

    session_factory = _make_session_factory(db)
    checkpointer = DatabaseCheckpointSaver(session_factory)
    graph = build_grievance_orchestration_graph(checkpointer)
    runtime = OrchestrationRuntime(
        session_factory=session_factory,
        acting_user_id=user.user_id,
        llm_gateway=llm_gateway,
        embedding_service=embedding_service,
    )
    config = {
        "configurable": {
            "thread_id": workflow_run_id,
            "runtime": runtime,
        }
    }
    initial_state = {
        "workflow_run_id": workflow_run_id,
        "grievance_id": grievance_id,
        "initiated_by": user.user_id,
        "language": payload.language,
        "completed_stages": [],
        "warnings": [],
        "retry_count": 0,
        "approval_decisions": {},
        "timestamps": {"started_at": utc_now().isoformat()},
    }

    result = graph.invoke(initial_state, config=config)

    refreshed = db.get(WorkflowRun, workflow_run_id)
    assert refreshed is not None
    _apply_graph_output_to_run(db, run=refreshed, result=result, acting_user=user)
    db.commit()
    db.refresh(refreshed)
    return _to_run_response(refreshed)


def get_workflow_status(
    db: Session,
    *,
    user: User,
    workflow_run_id: str,
) -> WorkflowRunResponse:
    ensure_workflow_audit_schemas_registered()
    run = db.get(WorkflowRun, workflow_run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    grievance = db.get(Grievance, run.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_workflow_grievance_access(db, user=user, grievance=grievance)
    return _to_run_response(run)


def list_grievance_workflows(
    db: Session,
    *,
    user: User,
    grievance_id: str,
) -> list[WorkflowRunResponse]:
    ensure_workflow_audit_schemas_registered()
    grievance = db.get(Grievance, grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_workflow_grievance_access(db, user=user, grievance=grievance)
    rows = list(
        db.execute(
            select(WorkflowRun)
            .where(WorkflowRun.grievance_id == grievance_id)
            .order_by(desc(WorkflowRun.created_at))
        )
        .scalars()
        .all()
    )
    return [_to_run_response(r) for r in rows]


def get_workflow_history(
    db: Session,
    *,
    user: User,
    workflow_run_id: str,
) -> WorkflowHistoryResponse:
    ensure_workflow_audit_schemas_registered()
    run = db.get(WorkflowRun, workflow_run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    grievance = db.get(Grievance, run.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    _check_workflow_grievance_access(db, user=user, grievance=grievance)
    events = list(
        db.execute(
            select(WorkflowStageEvent)
            .where(WorkflowStageEvent.workflow_run_id == workflow_run_id)
            .order_by(WorkflowStageEvent.started_at.asc())
        )
        .scalars()
        .all()
    )
    return WorkflowHistoryResponse(
        workflow_run_id=run.workflow_run_id,
        grievance_id=run.grievance_id,
        workflow_status=run.workflow_status,
        events=[
            WorkflowStageEventResponse(
                event_id=e.event_id,
                workflow_run_id=e.workflow_run_id,
                stage_name=e.stage_name,
                stage_status=e.stage_status,
                actor_user_id=e.actor_user_id,
                attempt_number=e.attempt_number,
                summary=e.summary,
                error_code=e.error_code,
                metadata=dict(e.metadata_json or {}),
                correlation_id=e.correlation_id,
                started_at=e.started_at,
                ended_at=e.ended_at,
            )
            for e in events
        ],
    )


def resume_workflow(
    db: Session,
    *,
    user: User,
    workflow_run_id: str,
    payload: ResumeWorkflowRequest,
    llm_gateway: LLMGateway,
    embedding_service: EmbeddingService | None = None,
) -> WorkflowRunResponse:
    """Reauthorize user, verify WAITING_FOR_REVIEW state, and resume from checkpoint."""
    ensure_workflow_audit_schemas_registered()
    run = db.get(WorkflowRun, workflow_run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    grievance = db.get(Grievance, run.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

    _check_workflow_grievance_access(db, user=user, grievance=grievance)

    if run.workflow_status != WorkflowStatus.WAITING_FOR_REVIEW.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow cannot be resumed from status '{run.workflow_status}'.",
        )

    session_factory = _make_session_factory(db)
    checkpointer = DatabaseCheckpointSaver(session_factory)
    graph = build_grievance_orchestration_graph(checkpointer)
    runtime = OrchestrationRuntime(
        session_factory=session_factory,
        acting_user_id=user.user_id,
        llm_gateway=llm_gateway,
        embedding_service=embedding_service,
    )
    config = {
        "configurable": {
            "thread_id": workflow_run_id,
            "runtime": runtime,
        }
    }

    result = graph.invoke(
        Command(resume={"action": payload.action, "notes": payload.notes}),
        config=config,
    )

    refreshed = db.get(WorkflowRun, workflow_run_id)
    assert refreshed is not None
    add_success_audit(
        db,
        action=WORKFLOW_ORCHESTRATION_RESUMED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=workflow_run_id,
        correlation_id=get_correlation_id(),
        metadata=WorkflowResumedMetadata(
            agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR,
            action=payload.action,
            workflow_status=WorkflowStatus(refreshed.workflow_status),
            outcome_reason="resumed_by_human",
        ),
    )
    _apply_graph_output_to_run(db, run=refreshed, result=result, acting_user=user)
    db.commit()
    db.refresh(refreshed)
    return _to_run_response(refreshed)


def cancel_workflow(
    db: Session,
    *,
    user: User,
    workflow_run_id: str,
    payload: CancelWorkflowRequest,
) -> WorkflowRunResponse:
    """Cancel an active RUNNING or WAITING_FOR_REVIEW workflow safely."""
    ensure_workflow_audit_schemas_registered()
    run = db.get(WorkflowRun, workflow_run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found.")
    grievance = db.get(Grievance, run.grievance_id)
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")

    _check_workflow_grievance_access(db, user=user, grievance=grievance)

    if run.workflow_status not in _ACTIVE_WORKFLOW_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow cannot be cancelled from status '{run.workflow_status}'.",
        )

    previous_status = WorkflowStatus(run.workflow_status)
    now = utc_now()
    run.workflow_status = WorkflowStatus.CANCELLED.value
    run.pending_human_approval = None
    run.cancelled_at = now
    run.cancelled_by_user_id = user.user_id
    run.updated_at = now

    db.add(
        WorkflowStageEvent(
            event_id=str(uuid.uuid4()),
            workflow_run_id=workflow_run_id,
            stage_name=run.current_stage,
            stage_status=WorkflowStageStatus.SKIPPED.value,
            actor_user_id=user.user_id,
            attempt_number=1,
            summary=f"Workflow cancelled by authorized officer. Reason: {payload.reason or 'unspecified'}",
            metadata_json={"cancelled_from": previous_status.value},
            correlation_id=get_correlation_id(),
            started_at=now,
            ended_at=now,
        )
    )
    add_success_audit(
        db,
        action=WORKFLOW_ORCHESTRATION_CANCELLED_ACTION,
        actor_type=_actor_type(user),
        actor_user_id=user.user_id,
        resource_type=AuditResourceType.WORKFLOW,
        resource_id=workflow_run_id,
        correlation_id=get_correlation_id(),
        metadata=WorkflowCancelledMetadata(
            actor_role=user.role,
            previous_status=previous_status,
            outcome_reason="cancelled_by_officer",
        ),
    )
    db.commit()
    db.refresh(run)
    return _to_run_response(run)
