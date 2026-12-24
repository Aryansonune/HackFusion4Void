"""Gemini LLM provider adapter built on the official google-genai SDK."""

from collections.abc import Callable
from typing import Any

from google import genai
from google.genai import errors as genai_errors, types as genai_types
import httpx
import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from app.ai.contracts import (
    AIProviderName,
    AIRequest,
    ProviderStructuredResult,
    TokenUsage,
)
from app.ai.errors import (
    AIAuthError,
    AIConfigurationError,
    AIInternalFailureError,
    AIInvalidStructuredOutputError,
    AIProviderUnavailableError,
    AIRateLimitError,
    AITimeoutError,
    InvalidAIRequestError,
    sanitize_error_message,
)

ClientFactory = Callable[..., Any]


def build_gemini_response_schema(output_schema: type[BaseModel]) -> dict[str, Any]:
    """Return a Gemini-compatible schema dict without unsupported ``additionalProperties``.

    Strict ``extra="forbid"`` validation is still enforced server-side via Pydantic v2
    when parsing the model response.
    """

    def _strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                key: _strip(val)
                for key, val in node.items()
                if key != "additionalProperties"
            }
        if isinstance(node, list):
            return [_strip(item) for item in node]
        return node

    return _strip(output_schema.model_json_schema())


def _default_client_factory(*, api_key: str, timeout_ms: int) -> genai.Client:
    """Create a configured google-genai Client with SDK retries disabled cleanly."""
    http_options = genai_types.HttpOptions(
        timeout=timeout_ms,
        retry_options=genai_types.HttpRetryOptions(attempts=1),
    )
    return genai.Client(api_key=api_key, http_options=http_options)


def _extract_token_usage(response: Any) -> TokenUsage:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return TokenUsage()
    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
    completion_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
    total_tokens = int(
        getattr(usage, "total_token_count", None) or (prompt_tokens + completion_tokens)
    )
    cached_tokens = int(getattr(usage, "cached_content_token_count", 0) or 0)
    thoughts_tokens = int(getattr(usage, "thoughts_token_count", 0) or 0)
    return TokenUsage(
        prompt_tokens=max(0, prompt_tokens),
        completion_tokens=max(0, completion_tokens),
        total_tokens=max(0, total_tokens),
        cached_tokens=max(0, cached_tokens),
        thoughts_tokens=max(0, thoughts_tokens),
    )


def _extract_finish_reason(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    reason = getattr(candidates[0], "finish_reason", None)
    if reason is None:
        return None
    return str(getattr(reason, "value", reason))


def _map_api_error(exc: genai_errors.APIError) -> Exception:
    code = getattr(exc, "code", None)
    status_int = int(code) if isinstance(code, int) else None
    safe_msg = sanitize_error_message(getattr(exc, "message", None) or str(exc))

    if status_int in (401, 403):
        return AIAuthError(
            f"Gemini authentication failed ({status_int}): {safe_msg}",
            provider=AIProviderName.GEMINI.value,
            http_status=status_int,
        )
    if status_int == 429:
        return AIRateLimitError(
            f"Gemini rate limit exceeded: {safe_msg}",
            provider=AIProviderName.GEMINI.value,
            http_status=429,
        )
    if status_int in (408, 504):
        return AITimeoutError(
            f"Gemini request timed out ({status_int}): {safe_msg}",
            provider=AIProviderName.GEMINI.value,
            http_status=status_int,
        )
    if status_int in (400, 404, 422):
        return InvalidAIRequestError(
            f"Gemini rejected request ({status_int}): {safe_msg}",
            provider=AIProviderName.GEMINI.value,
        )
    if status_int is not None and 500 <= status_int < 600:
        return AIProviderUnavailableError(
            f"Gemini service unavailable ({status_int}): {safe_msg}",
            provider=AIProviderName.GEMINI.value,
            http_status=status_int,
        )
    return AIProviderUnavailableError(
        f"Gemini API error: {safe_msg}",
        provider=AIProviderName.GEMINI.value,
        http_status=status_int,
    )


class GeminiLLMProvider:
    """Official google-genai SDK adapter returning strictly validated structured outputs."""

    provider_name = AIProviderName.GEMINI

    def __init__(
        self,
        *,
        api_key: SecretStr | str | None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        if isinstance(api_key, SecretStr):
            self._api_key_secret: SecretStr | None = api_key
        elif isinstance(api_key, str) and api_key.strip():
            self._api_key_secret = SecretStr(api_key.strip())
        else:
            self._api_key_secret = None
        self._client_factory = client_factory or _default_client_factory

    def _require_api_key(self) -> str:
        if self._api_key_secret is None:
            raise AIConfigurationError(
                "GEMINI_API_KEY is missing for Gemini provider.",
                provider=self.provider_name.value,
            )
        value = self._api_key_secret.get_secret_value().strip()
        if not value or value == "replace-with-gemini-api-key":
            raise AIConfigurationError(
                "GEMINI_API_KEY is missing or unconfigured.",
                provider=self.provider_name.value,
            )
        return value

    def _parse_structured_output(
        self,
        response: Any,
        output_schema: type[BaseModel],
    ) -> tuple[BaseModel, str | None]:
        parsed = getattr(response, "parsed", None)
        raw_text: str | None = None
        try:
            text_attr = getattr(response, "text", None)
            if isinstance(text_attr, str):
                raw_text = text_attr
        except Exception:
            raw_text = None

        if parsed is not None:
            try:
                if isinstance(parsed, output_schema):
                    return parsed, raw_text or parsed.model_dump_json()
                if isinstance(parsed, BaseModel):
                    validated = output_schema.model_validate(parsed.model_dump())
                    return validated, raw_text or validated.model_dump_json()
                if isinstance(parsed, dict):
                    validated = output_schema.model_validate(parsed)
                    return validated, raw_text or validated.model_dump_json()
            except ValidationError as exc:
                raise AIInvalidStructuredOutputError(
                    f"Gemini parsed output failed schema validation: {sanitize_error_message(str(exc))}",
                    provider=self.provider_name.value,
                ) from exc

        if raw_text is None or not raw_text.strip():
            raise AIInvalidStructuredOutputError(
                "Gemini response contained no structured JSON payload.",
                provider=self.provider_name.value,
            )

        try:
            validated = output_schema.model_validate_json(raw_text)
        except (ValidationError, ValueError) as exc:
            raise AIInvalidStructuredOutputError(
                f"Gemini text output is invalid for schema '{output_schema.__name__}': "
                f"{sanitize_error_message(str(exc))}",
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
        """Execute ``models.generate_content`` with structured JSON schema and mapped telemetry."""
        api_key = self._require_api_key()
        timeout_ms = max(100, int(round(timeout_seconds * 1000)))

        try:
            client = self._client_factory(api_key=api_key, timeout_ms=timeout_ms)
            gen_config = genai_types.GenerateContentConfig(
                system_instruction=request.system_instruction,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                response_mime_type="application/json",
                response_schema=build_gemini_response_schema(request.output_schema),
                http_options=genai_types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=genai_types.HttpRetryOptions(attempts=1),
                ),
            )
            response = client.models.generate_content(
                model=model_name,
                contents=request.user_content,
                config=gen_config,
            )
        except AIConfigurationError:
            raise
        except genai_errors.APIError as exc:
            raise _map_api_error(exc) from exc
        except (TimeoutError, httpx2.TimeoutException, httpx.TimeoutException) as exc:
            raise AITimeoutError(
                f"Gemini request timed out after {timeout_seconds:.1f}s.",
                provider=self.provider_name.value,
            ) from exc
        except (
            ConnectionError,
            OSError,
            httpx2.TransportError,
            httpx.TransportError,
        ) as exc:
            raise AIProviderUnavailableError(
                f"Gemini network transport error: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc
        except Exception as exc:
            raise AIInternalFailureError(
                f"Unexpected Gemini provider failure: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc

        validated, raw_text = self._parse_structured_output(response, request.output_schema)
        resolved_model = getattr(response, "model_version", None) or model_name
        return ProviderStructuredResult(
            raw_text=raw_text,
            parsed_payload=validated,
            resolved_model=str(resolved_model).strip() or model_name,
            token_usage=_extract_token_usage(response),
            finish_reason=_extract_finish_reason(response),
        )
