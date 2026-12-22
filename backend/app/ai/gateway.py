"""Provider-independent LLM Gateway enforcing allowlists, bounded retries, and telemetry."""

from collections.abc import Callable
import time
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.ai.config import (
    AIConfig,
    build_ai_config,
    error_code_to_outcome,
    require_approved_model,
)
from app.ai.contracts import (
    AIExecutionOutcome,
    AIProviderName,
    AIRequest,
    AIResponse,
    ModelMetadata,
    NormalizedAIError,
    ProviderStructuredResult,
)
from app.ai.errors import (
    AIConfigurationError,
    AIErrorCode,
    AIGatewayError,
    AIInternalFailureError,
    AIInvalidStructuredOutputError,
    RETRYABLE_AI_ERROR_CODES,
    sanitize_error_message,
)
from app.ai.providers.gemini import GeminiLLMProvider
from app.ai.providers.mock import MockLLMProvider
from app.ai.telemetry import AITelemetryTracker

OutputModelT = TypeVar("OutputModelT", bound=BaseModel)


class LLMProvider(Protocol):
    """Protocol implemented by all pluggable LLM backend adapters."""

    provider_name: AIProviderName

    def generate_structured(
        self,
        request: AIRequest,
        *,
        model_name: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
    ) -> ProviderStructuredResult:
        """Execute a single synchronous structured generation attempt."""
        ...


def build_default_provider(ai_config: AIConfig) -> LLMProvider:
    """Instantiate the configured provider adapter without exposing secrets."""
    if ai_config.provider == AIProviderName.MOCK:
        return MockLLMProvider()
    if ai_config.provider == AIProviderName.GEMINI:
        return GeminiLLMProvider(api_key=ai_config.gemini_api_key)
    raise AIConfigurationError(f"Unsupported AI provider '{ai_config.provider}'.")


def normalize_exception(
    exc: Exception,
    *,
    provider: AIProviderName,
    attempt_count: int = 1,
) -> tuple[AIGatewayError, NormalizedAIError]:
    """Convert any exception into a safe, secret-stripped gateway error and DTO."""
    if isinstance(exc, AIGatewayError):
        gateway_err = exc
    else:
        gateway_err = AIInternalFailureError(
            sanitize_error_message(str(exc)),
            provider=provider.value,
        )

    dto = NormalizedAIError(
        code=gateway_err.code,
        message=gateway_err.safe_message,
        retryable=gateway_err.retryable,
        provider=provider,
        http_status=gateway_err.http_status,
        attempt_count=max(1, attempt_count),
    )
    return gateway_err, dto


class LLMGateway:
    """Central Section 4.1 LLM orchestration gateway.

    Guarantees:
    - Fail-closed approved model allowlist check before invoking any provider.
    - Bounded retries with capped exponential backoff strictly on transient errors.
    - Never retries non-retryable auth, invalid request, config, unapproved model, or bad-schema errors.
    - Safe credential-free error normalization and non-fatal telemetry recording.
    """

    def __init__(
        self,
        *,
        config: AIConfig | None = None,
        provider: LLMProvider | None = None,
        telemetry: AITelemetryTracker | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.config = config or build_ai_config()
        self.provider = provider or build_default_provider(self.config)
        self.telemetry = telemetry or AITelemetryTracker(enabled=self.config.telemetry_enabled)
        self._sleep = sleep_fn or time.sleep

    def _compute_backoff_seconds(self, retry_index: int) -> float:
        raw = self.config.retry_base_delay_seconds * (2**retry_index)
        return min(self.config.retry_max_delay_seconds, max(0.0, raw))

    def execute_structured(self, request: AIRequest) -> AIResponse[BaseModel]:
        """Run a typed structured AI request through allowlist checks, retries, and telemetry."""
        started = time.perf_counter()
        requested_model = request.model_name or self.config.default_model
        temperature = (
            request.temperature if request.temperature is not None else self.config.temperature
        )
        max_output_tokens = (
            request.max_output_tokens
            if request.max_output_tokens is not None
            else self.config.max_output_tokens
        )
        timeout_seconds = (
            request.timeout_seconds
            if request.timeout_seconds is not None
            else self.config.request_timeout_seconds
        )

        # Fail closed before any outbound provider call or retries.
        try:
            approved_model = require_approved_model(
                requested_model,
                self.config,
                provider=self.provider.provider_name.value,
            )
        except AIGatewayError as exc:
            elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
            self.telemetry.record(
                provider=self.provider.provider_name,
                model_name=sanitize_error_message(requested_model, fallback="unknown")[:64]
                if len(requested_model.strip()) >= 2
                else "invalid",
                execution=request.execution,
                outcome=AIExecutionOutcome(error_code_to_outcome(exc.code)),
                latency_ms=elapsed_ms,
                attempt_count=1,
            )
            raise

        max_attempts = 1 + self.config.max_retries
        last_error: AIGatewayError | None = None

        for attempt_idx in range(max_attempts):
            attempt_num = attempt_idx + 1
            try:
                provider_result = self.provider.generate_structured(
                    request,
                    model_name=approved_model,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                gateway_err, _ = normalize_exception(
                    exc,
                    provider=self.provider.provider_name,
                    attempt_count=attempt_num,
                )
                last_error = gateway_err
                should_retry = (
                    gateway_err.retryable
                    and gateway_err.code in RETRYABLE_AI_ERROR_CODES
                    and attempt_num < max_attempts
                )
                if should_retry:
                    delay = self._compute_backoff_seconds(attempt_idx)
                    if delay > 0:
                        self._sleep(delay)
                    continue

                elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
                self.telemetry.record(
                    provider=self.provider.provider_name,
                    model_name=approved_model,
                    execution=request.execution,
                    outcome=AIExecutionOutcome(error_code_to_outcome(gateway_err.code)),
                    latency_ms=elapsed_ms,
                    attempt_count=attempt_num,
                )
                raise gateway_err from exc

            parsed = provider_result.parsed_payload
            if parsed is None or not isinstance(parsed, request.output_schema):
                schema_err = AIInvalidStructuredOutputError(
                    "Provider returned payload not matching requested output_schema.",
                    provider=self.provider.provider_name.value,
                )
                elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
                self.telemetry.record(
                    provider=self.provider.provider_name,
                    model_name=approved_model,
                    execution=request.execution,
                    outcome=AIExecutionOutcome.INVALID_OUTPUT,
                    latency_ms=elapsed_ms,
                    attempt_count=attempt_num,
                    token_usage=provider_result.token_usage,
                )
                raise schema_err

            elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
            warnings = self.telemetry.record(
                provider=self.provider.provider_name,
                model_name=approved_model,
                execution=request.execution,
                outcome=AIExecutionOutcome.SUCCESS,
                latency_ms=elapsed_ms,
                attempt_count=attempt_num,
                token_usage=provider_result.token_usage,
            )
            return AIResponse(
                outcome=AIExecutionOutcome.SUCCESS,
                output=parsed,
                model=ModelMetadata(
                    provider=self.provider.provider_name,
                    requested_model=approved_model,
                    resolved_model=approved_model,
                    approved_by_allowlist=True,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                ),
                usage=provider_result.token_usage,
                execution=request.execution,
                latency_ms=elapsed_ms,
                attempt_count=attempt_num,
                finish_reason=provider_result.finish_reason,
                telemetry_warnings=tuple(warnings),
            )

        assert last_error is not None  # pragma: no cover - defensive loop guard
        raise last_error
