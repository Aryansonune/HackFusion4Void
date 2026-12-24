"""Pydantic schemas for Phase 4.14 AI Evaluation & Observability."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.evals.metrics import MetricKind, MetricStatus


class StartEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["mock", "gemini"] = "mock"
    max_cases: int = Field(default=15, ge=1, le=20)
    baseline_run_id: str | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class EvalMetricItem(BaseModel):
    name: str
    kind: MetricKind
    value: float | None = None
    status: MetricStatus
    definition: str


class EvalCaseResult(BaseModel):
    case_id: str
    scenario_type: str
    language: str
    department_id: str
    is_sensitive: bool
    status: MetricStatus
    schema_valid: bool
    citation_valid: bool
    insufficient_evidence_match: bool
    expired_docs_excluded: bool
    unauthorized_docs_excluded: bool
    fallback_used: bool
    latency_ms: int
    failure_reasons: list[str] = Field(default_factory=list)


class WorkflowQualitySummary(BaseModel):
    status: MetricStatus
    total_runs: int = 0
    completed_runs: int = 0
    warning_runs: int = 0
    failed_runs: int = 0
    stage_success_rate: float | None = None
    human_gate_preservation_rate: float | None = None
    failure_categories: dict[str, int] = Field(default_factory=dict)


class EvaluationComparisonResult(BaseModel):
    baseline_run_id: str | None = None
    compatible: bool
    compatibility_status: Literal["COMPATIBLE", "NOT_AVAILABLE", "INCOMPATIBLE"]
    reason: str
    regression_detected: bool = False
    regressed_metrics: list[str] = Field(default_factory=list)
    metric_deltas: dict[str, float] = Field(default_factory=dict)


class EvaluationRunReport(BaseModel):
    run_id: str
    dataset_version: str
    metric_schema_version: str = "1.0"
    provider: str
    model_name: str
    mode: Literal["mock", "gemini"]
    created_by_user_id: str
    created_at: datetime
    total_cases: int
    passed_count: int
    failed_count: int
    warning_count: int
    not_evaluated_count: int
    recommendation_metrics: list[EvalMetricItem]
    rag_metrics: list[EvalMetricItem]
    workflow_metrics: WorkflowQualitySummary
    case_results: list[EvalCaseResult]
    comparison: EvaluationComparisonResult
    limitations: list[str]
    langfuse_enabled: bool = False
    idempotency_key: str | None = None


class EvaluationRunSummary(BaseModel):
    run_id: str
    dataset_version: str
    provider: str
    model_name: str
    mode: Literal["mock", "gemini"]
    created_at: datetime
    total_cases: int
    passed_count: int
    failed_count: int
    warning_count: int
    regression_detected: bool = False


class ObservabilityStageEvent(BaseModel):
    trace_id: str
    stage_name: str
    provider: str
    model_name: str
    latency_ms: int
    total_tokens: int
    status: str
    error_category: str | None = None
    retry_count: int = 0
    fallback_used: bool = False
    recorded_at: datetime


class ObservabilitySummaryResponse(BaseModel):
    langfuse_enabled: bool
    langfuse_configured: bool
    total_workflow_runs: int
    total_eval_runs: int
    recent_stage_events: list[ObservabilityStageEvent]
    workflow_quality: WorkflowQualitySummary
    privacy_guarantees: list[str]
