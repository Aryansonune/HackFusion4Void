"""Deterministic offline Mock LLM provider for Section 4.1 verification and test harnesses."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

from app.ai.contracts import (
    AIProviderName,
    AIRequest,
    ProviderStructuredResult,
    TokenUsage,
)
from app.ai.errors import (
    AIInvalidStructuredOutputError,
    sanitize_error_message,
)


@dataclass(frozen=True)
class MockStep:
    """Single scripted outcome returned or raised by ``MockLLMProvider``."""

    payload: BaseModel | dict | str | None = None
    exception: Exception | None = None
    prompt_tokens: int = 12
    completion_tokens: int = 8
    finish_reason: str = "STOP"
    resolved_model: str | None = None


class MockCallRecord(BaseModel):
    """Non-sensitive trace of one mock provider invocation for test assertions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    call_index: int
    model_name: str
    prompt_id: str
    prompt_version: str
    output_schema_name: str
    user_content_length: int
    timeout_seconds: float


class MockLLMProvider:
    """Deterministic zero-network provider supporting scripted success, failures, and retries."""

    provider_name = AIProviderName.MOCK

    def __init__(
        self,
        *,
        scripted_steps: list[MockStep] | None = None,
        default_factory: Callable[[AIRequest], BaseModel | dict | str] | None = None,
    ) -> None:
        self._steps: deque[MockStep] = deque(scripted_steps or [])
        self._default_factory = default_factory
        self.calls: list[MockCallRecord] = []

    def enqueue(self, step: MockStep) -> None:
        """Append another deterministic step to the mock queue."""
        self._steps.append(step)

    def _coerce_payload(
        self,
        raw_payload: BaseModel | dict | str | None,
        output_schema: type[BaseModel],
    ) -> tuple[BaseModel, str]:
        if raw_payload is None:
            raise AIInvalidStructuredOutputError(
                "Mock provider returned an empty structured payload.",
                provider=self.provider_name.value,
            )
        try:
            if isinstance(raw_payload, output_schema):
                validated = raw_payload
                raw_text = validated.model_dump_json()
            elif isinstance(raw_payload, BaseModel):
                validated = output_schema.model_validate(raw_payload.model_dump())
                raw_text = validated.model_dump_json()
            elif isinstance(raw_payload, dict):
                validated = output_schema.model_validate(raw_payload)
                raw_text = validated.model_dump_json()
            elif isinstance(raw_payload, str):
                validated = output_schema.model_validate_json(raw_payload)
                raw_text = raw_payload
            else:
                raise AIInvalidStructuredOutputError(
                    "Mock provider payload type cannot satisfy Pydantic schema.",
                    provider=self.provider_name.value,
                )
        except ValidationError as exc:
            raise AIInvalidStructuredOutputError(
                f"Structured output failed schema validation: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc
        return validated, raw_text

    def generate_structured(
        self,
        request: AIRequest,
        *,
        model_name: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: float,
    ) -> ProviderStructuredResult:
        """Execute one deterministic mock step without network or API credentials."""
        del temperature, max_output_tokens  # Kept in interface signature cleanly
        self.calls.append(
            MockCallRecord(
                call_index=len(self.calls) + 1,
                model_name=model_name,
                prompt_id=request.execution.prompt_id,
                prompt_version=request.execution.prompt_version,
                output_schema_name=request.output_schema.__name__,
                user_content_length=len(request.user_content),
                timeout_seconds=timeout_seconds,
            )
        )

        if self._steps:
            step = self._steps.popleft()
            if step.exception is not None:
                raise step.exception
            validated, raw_text = self._coerce_payload(step.payload, request.output_schema)
            total = step.prompt_tokens + step.completion_tokens
            return ProviderStructuredResult(
                raw_text=raw_text,
                parsed_payload=validated,
                resolved_model=step.resolved_model or model_name,
                token_usage=TokenUsage(
                    prompt_tokens=step.prompt_tokens,
                    completion_tokens=step.completion_tokens,
                    total_tokens=total,
                ),
                finish_reason=step.finish_reason,
            )

        if self._default_factory is not None:
            produced = self._default_factory(request)
            validated, raw_text = self._coerce_payload(produced, request.output_schema)
            return ProviderStructuredResult(
                raw_text=raw_text,
                parsed_payload=validated,
                resolved_model=model_name,
                token_usage=TokenUsage(prompt_tokens=16, completion_tokens=12, total_tokens=28),
                finish_reason="STOP",
            )

        raise AIInvalidStructuredOutputError(
            "MockLLMProvider has no remaining scripted responses or default factory.",
            provider=self.provider_name.value,
        )
