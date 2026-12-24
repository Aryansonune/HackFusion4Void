"""Phase 4.12 LangGraph workflow orchestration API endpoints."""

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.orm import Session

from app.agents.orchestration.service import (
    cancel_workflow,
    get_orchestration_llm_gateway,
    get_workflow_history,
    get_workflow_status,
    list_grievance_workflows,
    resume_workflow,
    start_grievance_workflow,
)
from app.ai import LLMGateway
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.workflow import (
    CancelWorkflowRequest,
    ResumeWorkflowRequest,
    StartWorkflowRequest,
    WorkflowHistoryResponse,
    WorkflowRunResponse,
)

router = APIRouter(prefix="/api/v1", tags=["workflows"])


@router.post(
    "/grievances/{grievance_id}/workflow",
    response_model=WorkflowRunResponse,
    status_code=status.HTTP_200_OK,
    name="start_grievance_workflow_endpoint",
)
def start_grievance_workflow_endpoint(
    grievance_id: str,
    payload: StartWorkflowRequest | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    llm_gateway: LLMGateway = Depends(get_orchestration_llm_gateway),
) -> WorkflowRunResponse:
    effective_payload = payload or StartWorkflowRequest()
    if idempotency_key and not effective_payload.idempotency_key:
        effective_payload = StartWorkflowRequest(
            language=effective_payload.language,
            idempotency_key=idempotency_key,
        )
    return start_grievance_workflow(
        db,
        user=current_user,
        grievance_id=grievance_id,
        payload=effective_payload,
        llm_gateway=llm_gateway,
    )


@router.get(
    "/grievances/{grievance_id}/workflows",
    response_model=list[WorkflowRunResponse],
    name="list_grievance_workflows_endpoint",
)
def list_grievance_workflows_endpoint(
    grievance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> list[WorkflowRunResponse]:
    return list_grievance_workflows(db, user=current_user, grievance_id=grievance_id)


@router.get(
    "/workflows/{workflow_run_id}",
    response_model=WorkflowRunResponse,
    name="get_workflow_status_endpoint",
)
def get_workflow_status_endpoint(
    workflow_run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> WorkflowRunResponse:
    return get_workflow_status(db, user=current_user, workflow_run_id=workflow_run_id)


@router.get(
    "/workflows/{workflow_run_id}/history",
    response_model=WorkflowHistoryResponse,
    name="get_workflow_history_endpoint",
)
def get_workflow_history_endpoint(
    workflow_run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> WorkflowHistoryResponse:
    return get_workflow_history(db, user=current_user, workflow_run_id=workflow_run_id)


@router.post(
    "/workflows/{workflow_run_id}/resume",
    response_model=WorkflowRunResponse,
    name="resume_workflow_endpoint",
)
def resume_workflow_endpoint(
    workflow_run_id: str,
    payload: ResumeWorkflowRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    llm_gateway: LLMGateway = Depends(get_orchestration_llm_gateway),
) -> WorkflowRunResponse:
    return resume_workflow(
        db,
        user=current_user,
        workflow_run_id=workflow_run_id,
        payload=payload or ResumeWorkflowRequest(),
        llm_gateway=llm_gateway,
    )


@router.post(
    "/workflows/{workflow_run_id}/cancel",
    response_model=WorkflowRunResponse,
    name="cancel_workflow_endpoint",
)
def cancel_workflow_endpoint(
    workflow_run_id: str,
    payload: CancelWorkflowRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> WorkflowRunResponse:
    return cancel_workflow(
        db,
        user=current_user,
        workflow_run_id=workflow_run_id,
        payload=payload or CancelWorkflowRequest(),
    )
