"""Phase 4.13 Controlled Workflow Automation API endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.agents.automation.service import (
    create_manual_action_proposal,
    evaluate_grievance_automation,
    execute_approved_proposal,
    get_automation_history,
    list_action_proposals,
    list_automation_tasks,
    review_action_proposal,
)
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.automation import (
    AutomationHistoryResponse,
    AutomationProposalResponse,
    AutomationTaskResponse,
    CreateTaskProposalRequest,
    EvaluateRulesRequest,
    ReviewProposalRequest,
    RuleEvaluationResponse,
)

router = APIRouter(prefix="/api/v1", tags=["automation"])


@router.post(
    "/grievances/{grievance_id}/automation/evaluate",
    response_model=RuleEvaluationResponse,
    name="evaluate_grievance_automation_endpoint",
)
def evaluate_grievance_automation_endpoint(
    grievance_id: str,
    payload: EvaluateRulesRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> RuleEvaluationResponse:
    return evaluate_grievance_automation(
        db,
        user=current_user,
        grievance_id=grievance_id,
        payload=payload or EvaluateRulesRequest(),
    )


@router.get(
    "/automation/tasks",
    response_model=list[AutomationTaskResponse],
    name="list_automation_tasks_endpoint",
)
def list_automation_tasks_endpoint(
    grievance_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> list[AutomationTaskResponse]:
    return list_automation_tasks(db, user=current_user, grievance_id=grievance_id)


@router.get(
    "/automation/proposals",
    response_model=list[AutomationProposalResponse],
    name="list_action_proposals_endpoint",
)
def list_action_proposals_endpoint(
    grievance_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> list[AutomationProposalResponse]:
    return list_action_proposals(db, user=current_user, grievance_id=grievance_id)


@router.post(
    "/grievances/{grievance_id}/automation/proposals",
    response_model=AutomationProposalResponse,
    name="create_action_proposal_endpoint",
)
def create_action_proposal_endpoint(
    grievance_id: str,
    payload: CreateTaskProposalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> AutomationProposalResponse:
    return create_manual_action_proposal(
        db,
        user=current_user,
        grievance_id=grievance_id,
        payload=payload,
    )


@router.post(
    "/automation/proposals/{proposal_id}/review",
    response_model=AutomationProposalResponse,
    name="review_action_proposal_endpoint",
)
def review_action_proposal_endpoint(
    proposal_id: str,
    payload: ReviewProposalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> AutomationProposalResponse:
    return review_action_proposal(
        db,
        user=current_user,
        proposal_id=proposal_id,
        payload=payload,
    )


@router.post(
    "/automation/proposals/{proposal_id}/execute",
    response_model=AutomationProposalResponse,
    name="execute_approved_proposal_endpoint",
)
def execute_approved_proposal_endpoint(
    proposal_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> AutomationProposalResponse:
    return execute_approved_proposal(
        db,
        user=current_user,
        proposal_id=proposal_id,
    )


@router.get(
    "/grievances/{grievance_id}/automation/history",
    response_model=AutomationHistoryResponse,
    name="get_automation_history_endpoint",
)
def get_automation_history_endpoint(
    grievance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> AutomationHistoryResponse:
    return get_automation_history(db, user=current_user, grievance_id=grievance_id)
