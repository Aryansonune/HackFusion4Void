"""Typed LangGraph workflow state for Phase 4.12 grievance orchestration."""

from typing import Any, TypedDict


class OrchestrationState(TypedDict, total=False):
    """Minimal, PII-safe state persisted across LangGraph checkpoints.

    Secrets, credentials, raw citizen complaint text, and internal LLM prompts
    must NEVER be stored in this state.
    """

    workflow_run_id: str
    grievance_id: str
    initiated_by: str
    language: str
    current_stage: str
    workflow_status: str

    grievance_context: dict[str, Any]
    triage_result: dict[str, Any] | None
    duplicate_result: dict[str, Any] | None
    retrieval_result: dict[str, Any] | None
    investigation_context: dict[str, Any] | None
    recommendation_result: dict[str, Any] | None
    communication_draft_result: dict[str, Any] | None

    pending_human_approval: str | None
    approval_decisions: dict[str, Any]
    completed_stages: list[str]
    warnings: list[str]

    failed_stage: str | None
    retry_count: int
    error_code: str | None
    safe_error_message: str | None

    timestamps: dict[str, str]
    execution_metadata: dict[str, Any]
