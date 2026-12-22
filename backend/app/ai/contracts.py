"""Strongly typed Pydantic v2 contracts for the Phase 4 AI Core foundation."""

from datetime import datetime
from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.errors import AIErrorCode
from app.models.audit_log import AuditAgentName


OutputModelT = TypeVar("OutputModelT", bound=BaseModel)


class AIProviderName(str, Enum):
    """Supported LLM backend providers."""

    GEMINI = "gemini"
    MOCK = "mock"


class AIExecutionOutcome(str, Enum):
    """Normalized outcome states for telemetry, audit bridge, and callers."""

    SUCCESS = "SUCCESS"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILURE = "AUTH_FAILURE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    UNAPPROVED_MODEL = "UNAPPROVED_MODEL"
    CONFIG_ERROR = "CONFIG_ERROR"
    INTERNAL_FAILURE = "INTERNAL_FAILURE"


class RedactionMode(str, Enum):
    """PII minimization strictness modes."""

    STANDARD = "STANDARD"
    STRICT_PROTECTED = "STRICT_PROTECTED"


class PromptMetadata(BaseModel):
    """Immutable provenance metadata for a registered versioned prompt template."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    version: str = Field(min_length=1, max_length=32, pattern=r"^v[0-9]+(\.[0-9]+)*$")
    purpose: str = Field(min_length=4, max_length=200)
    expected_output_schema_name: str = Field(min_length=2, max_length=100)
    pii_minimization_required: bool = True
    supports_strict_protected: bool = True


class PromptTemplateVariableSpec(BaseModel):
    """Declarative specification for one named prompt template input variable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    required: bool = True
    max_length: int = Field(default=4000, ge=1, le=20000)


class PromptDefinition(BaseModel):
    """Complete immutable definition stored inside the versioned prompt registry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metadata: PromptMetadata
    system_instruction: str = Field(min_length=10, max_length=8000)
    user_template: str = Field(min_length=5, max_length=16000)
    variables: tuple[PromptTemplateVariableSpec, ...] = ()


class PromptRenderResult(BaseModel):
    """Rendered prompt pair maintaining strict system vs untrusted user content separation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metadata: PromptMetadata
    system_instruction: str = Field(min_length=1)
    user_content: str = Field(min_length=1)


class RedactionSummary(BaseModel):
    """Counts and non-sensitive audit telemetry for a PII redaction pass (never stores raw PII)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: RedactionMode
    redactions_applied: int = Field(ge=0)
    email_count: int = Field(default=0, ge=0)
    phone_count: int = Field(default=0, ge=0)
    aadhaar_like_count: int = Field(default=0, ge=0)
    pan_like_count: int = Field(default=0, ge=0)
    identifier_count: int = Field(default=0, ge=0)
    secret_token_count: int = Field(default=0, ge=0)
    strict_identity_marker_count: int = Field(default=0, ge=0)
    original_length: int = Field(ge=0)
    redacted_length: int = Field(ge=0)


class RedactionResult(BaseModel):
    """Redacted text together with deterministic entity-count statistics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    redacted_text: str
    summary: RedactionSummary


class ModelMetadata(BaseModel):
    """Model execution provenance returned by a gateway invocation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: AIProviderName
    requested_model: str = Field(min_length=2, max_length=64)
    resolved_model: str = Field(min_length=2, max_length=64)
    approved_by_allowlist: bool
    temperature: float = Field(ge=0.0, le=2.0)
    max_output_tokens: int = Field(ge=1)


class TokenUsage(BaseModel):
    """Normalized token accounting across providers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    thoughts_tokens: int = Field(default=0, ge=0)


class NormalizedAIError(BaseModel):
    """Safe, credential-free error structure returned or logged when AI execution fails."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: AIErrorCode
    message: str = Field(min_length=1, max_length=256)
    retryable: bool
    provider: AIProviderName | None = None
    http_status: int | None = None
    attempt_count: int = Field(default=1, ge=1)


class AgentExecutionMetadata(BaseModel):
    """Execution provenance attached to an AI gateway invocation (never contains raw prompts/PII)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_name: AuditAgentName
    correlation_id: str | None = Field(default=None, max_length=64)
    grievance_id: str | None = Field(default=None, max_length=64)
    prompt_id: str = Field(min_length=2, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=32)
    redaction_mode: RedactionMode = RedactionMode.STANDARD
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False


class AITelemetryRecord(BaseModel):
    """Non-sensitive execution metrics collected safely by the telemetry tracker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: AIProviderName
    model_name: str = Field(min_length=2, max_length=64)
    agent_name: AuditAgentName
    prompt_id: str
    prompt_version: str
    outcome: AIExecutionOutcome
    latency_ms: int = Field(ge=0)
    attempt_count: int = Field(ge=1)
    retry_count: int = Field(ge=0)
    token_usage: TokenUsage
    correlation_id: str | None = None
    grievance_id: str | None = None
    recorded_at: datetime


class AIRequest(BaseModel):
    """Typed request submitted to the provider-independent LLMGateway."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    system_instruction: str = Field(min_length=1, max_length=8000)
    user_content: str = Field(min_length=1, max_length=32000)
    output_schema: type[BaseModel]
    execution: AgentExecutionMetadata
    model_name: str | None = Field(default=None, min_length=2, max_length=64)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, ge=64, le=8192)
    timeout_seconds: float | None = Field(default=None, ge=0.1, le=120.0)

    @field_validator("output_schema")
    @classmethod
    def _validate_output_schema(cls, value: type[BaseModel]) -> type[BaseModel]:
        if not isinstance(value, type) or not issubclass(value, BaseModel):
            raise ValueError("output_schema must be a Pydantic BaseModel subclass.")
        return value


class ProviderStructuredResult(BaseModel):
    """Internal raw structured response returned by an LLM provider adapter before gateway assembly."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_text: str | None = None
    parsed_payload: BaseModel | None = None
    resolved_model: str = Field(min_length=2, max_length=64)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    finish_reason: str | None = None


class AIResponse(BaseModel, Generic[OutputModelT]):
    """Complete typed response produced by LLMGateway after schema validation and telemetry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: AIExecutionOutcome = AIExecutionOutcome.SUCCESS
    output: OutputModelT
    model: ModelMetadata
    usage: TokenUsage
    execution: AgentExecutionMetadata
    latency_ms: int = Field(ge=0)
    attempt_count: int = Field(default=1, ge=1)
    finish_reason: str | None = None
    telemetry_warnings: tuple[str, ...] = ()
