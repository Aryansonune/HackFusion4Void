"""Phase 4.14 AI Evaluation & Observability API endpoints."""

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.ai.evals.harness import (
    compare_evaluation_runs,
    execute_evaluation_run,
    format_evaluation_markdown,
    get_evaluation_report,
    get_observability_summary,
    list_evaluation_runs,
)
from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.evaluation import (
    EvaluationComparisonResult,
    EvaluationRunReport,
    EvaluationRunSummary,
    ObservabilitySummaryResponse,
    StartEvaluationRequest,
)

router = APIRouter(prefix="/api/v1", tags=["evaluations"])


@router.post(
    "/evaluations/runs",
    response_model=EvaluationRunReport,
    name="start_evaluation_run_endpoint",
)
def start_evaluation_run_endpoint(
    payload: StartEvaluationRequest | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> EvaluationRunReport:
    eff = payload or StartEvaluationRequest()
    if idempotency_key and not eff.idempotency_key:
        eff = StartEvaluationRequest(
            mode=eff.mode,
            max_cases=eff.max_cases,
            baseline_run_id=eff.baseline_run_id,
            idempotency_key=idempotency_key,
        )
    return execute_evaluation_run(db, user=current_user, payload=eff)


@router.get(
    "/evaluations/runs",
    response_model=list[EvaluationRunSummary],
    name="list_evaluation_runs_endpoint",
)
def list_evaluation_runs_endpoint(
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> list[EvaluationRunSummary]:
    return list_evaluation_runs(user=current_user)


@router.get(
    "/evaluations/runs/{run_id}",
    response_model=EvaluationRunReport,
    name="get_evaluation_report_endpoint",
)
def get_evaluation_report_endpoint(
    run_id: str,
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> EvaluationRunReport:
    return get_evaluation_report(user=current_user, run_id=run_id)


@router.get(
    "/evaluations/runs/{run_id}/export",
    name="export_evaluation_report_endpoint",
)
def export_evaluation_report_endpoint(
    run_id: str,
    fmt: str = Query(default="markdown", pattern="^(markdown|json)$"),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
):
    report = get_evaluation_report(user=current_user, run_id=run_id)
    if fmt == "json":
        return report
    return PlainTextResponse(format_evaluation_markdown(report), media_type="text/markdown")


@router.get(
    "/evaluations/runs/{run_id}/compare",
    response_model=EvaluationComparisonResult,
    name="compare_evaluation_runs_endpoint",
)
def compare_evaluation_runs_endpoint(
    run_id: str,
    baseline_run_id: str = Query(...),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> EvaluationComparisonResult:
    curr = get_evaluation_report(user=current_user, run_id=run_id)
    base = get_evaluation_report(user=current_user, run_id=baseline_run_id)
    return compare_evaluation_runs(curr, base)


@router.get(
    "/observability/summary",
    response_model=ObservabilitySummaryResponse,
    name="get_observability_summary_endpoint",
)
def get_observability_summary_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> ObservabilitySummaryResponse:
    return get_observability_summary(db, user=current_user)
