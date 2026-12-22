"""Bridge connecting Phase 4 AI Core executions to Phase 3 append-only audit logs."""

from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy.orm import Session

from app.ai.config import is_audit_model_approved
from app.ai.contracts import (
    AIExecutionOutcome,
    AIProviderName,
    AIResponse,
    AgentExecutionMetadata,
    RedactionMode,
)
from app.ai.errors import AIErrorCode, AIGatewayError
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditLog,
    AuditOutcome,
    AuditResourceType,
)
from app.schemas.audit import (
    AgentNameStr,
    AuditMetadataBase,
    register_audit_event_schema,
)
from app.services import audit_service

AI_GATEWAY_EXECUTED_ACTION = "AI_GATEWAY_EXECUTED"


class AiGatewayExecutedMetadata(AuditMetadataBase):
    """Strict non-PII allowlisted audit metadata for Phase 4 Section 4.1 AI gateway invocations."""

    agent_name: AgentNameStr
    provider: AIProviderName
    prompt_id: Annotated[
        str,
        Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$"),
    ]
    prompt_version: Annotated[
        str,
        Field(min_length=1, max_length=32, pattern=r"^v[0-9]+(\.[0-9]+)*$"),
    ]
    execution_outcome: AIExecutionOutcome
    latency_ms: Annotated[int, Field(ge=0, le=600000)]
    attempt_count: Annotated[int, Field(ge=1, le=20)]
    redaction_mode: RedactionMode
    redactions_applied: Annotated[int, Field(ge=0, le=100000)]
    prompt_tokens: Annotated[int, Field(ge=0, le=10_000_000)]
    completion_tokens: Annotated[int, Field(ge=0, le=10_000_000)]
    total_tokens: Annotated[int, Field(ge=0, le=10_000_000)]
    error_code: AIErrorCode | None = None
    outcome_reason: Literal[
        "completed",
        "timeout",
        "rate_limited",
        "auth_failure",
        "provider_unavailable",
        "invalid_structured_output",
        "unapproved_model_blocked",
        "configuration_error",
        "internal_failure",
    ]


def _build_ai_gateway_executed_summary(
    meta: AuditMetadataBase,
    outcome: AuditOutcome,
) -> str:
    assert isinstance(meta, AiGatewayExecutedMetadata)
    return (
        f"AI gateway execution {outcome.value.lower()} "
        f"(agent={meta.agent_name}, provider={meta.provider.value}, "
        f"prompt={meta.prompt_id}@{meta.prompt_version}, "
        f"outcome={meta.execution_outcome.value}, attempts={meta.attempt_count})."
    )


def ensure_ai_gateway_audit_schema_registered() -> None:
    """Register the strict Section 4.1 AI_GATEWAY_EXECUTED schema idempotently."""
    register_audit_event_schema(
        AI_GATEWAY_EXECUTED_ACTION,
        AiGatewayExecutedMetadata,
        summary_builder=_build_ai_gateway_executed_summary,
    )


ensure_ai_gateway_audit_schema_registered()


def _map_error_to_outcome_fields(
    error: AIGatewayError,
) -> tuple[
    AIExecutionOutcome,
    Literal[
        "completed",
        "timeout",
        "rate_limited",
        "auth_failure",
        "provider_unavailable",
        "invalid_structured_output",
        "unapproved_model_blocked",
        "configuration_error",
        "internal_failure",
    ],
]:
    mapping: dict[
        AIErrorCode,
        tuple[AIExecutionOutcome, str],
    ] = {
        AIErrorCode.TIMEOUT: (AIExecutionOutcome.TIMEOUT, "timeout"),
        AIErrorCode.RATE_LIMITED: (AIExecutionOutcome.RATE_LIMITED, "rate_limited"),
        AIErrorCode.AUTH_FAILURE: (AIExecutionOutcome.AUTH_FAILURE, "auth_failure"),
        AIErrorCode.PROVIDER_UNAVAILABLE: (
            AIExecutionOutcome.PROVIDER_UNAVAILABLE,
            "provider_unavailable",
        ),
        AIErrorCode.INVALID_STRUCTURED_OUTPUT: (
            AIExecutionOutcome.INVALID_OUTPUT,
            "invalid_structured_output",
        ),
        AIErrorCode.UNAPPROVED_MODEL: (
            AIExecutionOutcome.UNAPPROVED_MODEL,
            "unapproved_model_blocked",
        ),
        AIErrorCode.CONFIGURATION_ERROR: (
            AIExecutionOutcome.CONFIG_ERROR,
            "configuration_error",
        ),
        AIErrorCode.INVALID_REQUEST: (
            AIExecutionOutcome.CONFIG_ERROR,
            "configuration_error",
        ),
        AIErrorCode.PROMPT_NOT_FOUND: (
            AIExecutionOutcome.CONFIG_ERROR,
            "configuration_error",
        ),
        AIErrorCode.PROMPT_RENDER_ERROR: (
            AIExecutionOutcome.CONFIG_ERROR,
            "configuration_error",
        ),
        AIErrorCode.INTERNAL_FAILURE: (
            AIExecutionOutcome.INTERNAL_FAILURE,
            "internal_failure",
        ),
    }
    execution_outcome, reason = mapping.get(
        error.code,
        (AIExecutionOutcome.INTERNAL_FAILURE, "internal_failure"),
    )
    return execution_outcome, reason  # type: ignore[return-value]


def add_gateway_success_audit(
    db: Session,
    *,
    response: AIResponse,
    redactions_applied: int = 0,
    resource_type: AuditResourceType = AuditResourceType.WORKFLOW,
    resource_id: str | None = None,
) -> AuditLog:
    """Attach a validated SUCCESS AI audit log inside the caller's open transaction.

    Note: ``audit_service`` enforces ``approved_audit_model_names`` fail-closed validation,
    keeping AI execution allowlists and audit persistence allowlists aligned without bypasses.
    """
    ensure_ai_gateway_audit_schema_registered()
    resolved_resource_id = (
        resource_id if resource_id is not None else response.execution.grievance_id
    )
    has_grievance = (
        resource_type == AuditResourceType.GRIEVANCE and resolved_resource_id is not None
    )
    metadata = AiGatewayExecutedMetadata(
        agent_name=response.execution.agent_name.value,
        provider=response.model.provider,
        prompt_id=response.execution.prompt_id,
        prompt_version=response.execution.prompt_version,
        execution_outcome=response.outcome,
        latency_ms=response.latency_ms,
        attempt_count=response.attempt_count,
        redaction_mode=response.execution.redaction_mode,
        redactions_applied=redactions_applied,
        prompt_tokens=response.usage.prompt_tokens,
        completion_tokens=response.usage.completion_tokens,
        total_tokens=response.usage.total_tokens,
        error_code=None,
        outcome_reason="completed",
    )
    return audit_service.add_success_audit(
        db,
        action=AI_GATEWAY_EXECUTED_ACTION,
        actor_type=AuditActorType.AI_SYSTEM,
        actor_user_id=None,
        resource_type=resource_type,
        resource_id=resolved_resource_id,
        metadata=metadata,
        policy_sensitive=response.execution.policy_sensitive,
        policy_identity_hiding=response.execution.policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=response.execution.correlation_id,
        agent_name=response.execution.agent_name.value,
        model_name=response.model.resolved_model,
    )


def record_gateway_failure_audit(
    db: Session,
    *,
    execution: AgentExecutionMetadata,
    model_name: str,
    provider: AIProviderName,
    error: AIGatewayError,
    latency_ms: int,
    attempt_count: int = 1,
    redactions_applied: int = 0,
    resource_type: AuditResourceType = AuditResourceType.WORKFLOW,
    resource_id: str | None = None,
    raise_on_audit_failure: bool = True,
) -> None:
    """Persist an isolated FAILURE AI audit record after transaction rollback.

    If ``error`` represents a pre-execution block for an unapproved model name (not permitted
    in ``settings.approved_audit_model_names``), records cleanly under ``AuditActorType.SYSTEM``
    without storing untrusted unapproved model strings in ``AuditLog.model_name``.
    """
    ensure_ai_gateway_audit_schema_registered()
    resolved_resource_id = (
        resource_id if resource_id is not None else execution.grievance_id
    )
    has_grievance = (
        resource_type == AuditResourceType.GRIEVANCE and resolved_resource_id is not None
    )
    execution_outcome, outcome_reason = _map_error_to_outcome_fields(error)
    metadata = AiGatewayExecutedMetadata(
        agent_name=execution.agent_name.value,
        provider=provider,
        prompt_id=execution.prompt_id,
        prompt_version=execution.prompt_version,
        execution_outcome=execution_outcome,
        latency_ms=max(0, latency_ms),
        attempt_count=max(1, attempt_count),
        redaction_mode=execution.redaction_mode,
        redactions_applied=redactions_applied,
        prompt_tokens=0,
        completion_tokens=0,
        total_tokens=0,
        error_code=error.code,
        outcome_reason=outcome_reason,
    )

    if error.code == AIErrorCode.UNAPPROVED_MODEL and not is_audit_model_approved(model_name):
        actor_type = AuditActorType.SYSTEM
        audit_agent: str | None = None
        audit_model: str | None = None
    else:
        actor_type = AuditActorType.AI_SYSTEM
        audit_agent = execution.agent_name.value
        audit_model = model_name

    audit_service.record_business_failure_audit(
        db,
        action=AI_GATEWAY_EXECUTED_ACTION,
        actor_type=actor_type,
        actor_user_id=None,
        resource_type=resource_type,
        resource_id=resolved_resource_id,
        outcome=AuditOutcome.FAILURE,
        metadata=metadata,
        policy_sensitive=execution.policy_sensitive,
        policy_identity_hiding=execution.policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=execution.correlation_id,
        agent_name=audit_agent,
        model_name=audit_model,
        raise_on_persist_error=raise_on_audit_failure,
    )


def add_ai_domain_audit(
    db: Session,
    *,
    action: AuditAction,
    execution: AgentExecutionMetadata,
    model_name: str,
    metadata: AuditMetadataBase,
    resource_type: AuditResourceType = AuditResourceType.GRIEVANCE,
    resource_id: str | None = None,
) -> AuditLog:
    """Record a reserved Phase 4 domain AI_* audit event (used by 4.2+ agents)."""
    resolved_resource_id = (
        resource_id if resource_id is not None else execution.grievance_id
    )
    has_grievance = (
        resource_type == AuditResourceType.GRIEVANCE and resolved_resource_id is not None
    )
    return audit_service.add_success_audit(
        db,
        action=action,
        actor_type=AuditActorType.AI_SYSTEM,
        actor_user_id=None,
        resource_type=resource_type,
        resource_id=resolved_resource_id,
        metadata=metadata,
        policy_sensitive=execution.policy_sensitive,
        policy_identity_hiding=execution.policy_identity_hiding,
        has_grievance=has_grievance,
        correlation_id=execution.correlation_id,
        agent_name=execution.agent_name.value,
        model_name=model_name,
    )
