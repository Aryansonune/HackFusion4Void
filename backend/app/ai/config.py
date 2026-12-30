"""Centralized AI configuration, provider validation, and fail-closed model approval checks."""

import re

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.ai.contracts import AIProviderName
from app.ai.errors import AIConfigurationError, AIErrorCode, UnapprovedModelError
from app.config import Settings, settings as default_settings

MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,63}$")


class AIConfig(BaseModel):
    """Validated runtime configuration for the AI Gateway and providers.

    Secrets such as ``gemini_api_key`` are wrapped in Pydantic ``SecretStr`` so they never
    appear in reprs, exception strings, or telemetry payloads.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: AIProviderName = AIProviderName.GEMINI
    gemini_api_key: SecretStr | None = None
    default_model: str = Field(default="gemini-3.5-flash-lite", min_length=2, max_length=64)
    approved_models: tuple[str, ...] = ()
    request_timeout_seconds: float = Field(default=15.0, ge=0.1, le=120.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_base_delay_seconds: float = Field(default=0.25, ge=0.0, le=10.0)
    retry_max_delay_seconds: float = Field(default=2.0, ge=0.0, le=60.0)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    telemetry_enabled: bool = True

    @field_validator("default_model")
    @classmethod
    def _validate_default_model(cls, value: str) -> str:
        return normalize_model_name(value)

    @field_validator("approved_models", mode="before")
    @classmethod
    def _validate_approved_models(cls, value: object) -> tuple[str, ...]:
        if value is None:
            return ()
        items = list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]
        normalized: list[str] = []
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, str):
                raise ValueError("Each approved model name must be a string.")
            cleaned = normalize_model_name(item)
            if cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
        return tuple(normalized)

    def require_gemini_api_key(self) -> str:
        """Return the raw Gemini API key or fail cleanly without exposing secret details."""
        if self.gemini_api_key is None:
            raise AIConfigurationError(
                "GEMINI_API_KEY is required when AI provider is 'gemini'.",
                provider=AIProviderName.GEMINI.value,
            )
        secret = self.gemini_api_key.get_secret_value().strip()
        if not secret or secret == "replace-with-gemini-api-key":
            raise AIConfigurationError(
                "GEMINI_API_KEY is missing or still set to placeholder value.",
                provider=AIProviderName.GEMINI.value,
            )
        return secret


def normalize_model_name(model_name: str) -> str:
    """Validate and trim a candidate model identifier."""
    if not isinstance(model_name, str):
        raise ValueError("Model name must be a string.")
    cleaned = model_name.strip()
    if not MODEL_NAME_RE.match(cleaned):
        raise ValueError(f"Invalid model name format '{cleaned}'.")
    return cleaned


def is_model_approved(model_name: str, ai_config: AIConfig) -> bool:
    """Return True iff ``model_name`` matches an explicit entry in ``ai_config.approved_models``."""
    try:
        cleaned = normalize_model_name(model_name)
    except ValueError:
        return False
    return cleaned in ai_config.approved_models


def require_approved_model(
    model_name: str,
    ai_config: AIConfig,
    *,
    provider: str | None = None,
) -> str:
    """Fail closed unless ``model_name`` is valid and explicitly present in ``approved_models``."""
    try:
        cleaned = normalize_model_name(model_name)
    except ValueError as exc:
        raise UnapprovedModelError(str(model_name), provider=provider) from exc
    if not ai_config.approved_models or cleaned not in ai_config.approved_models:
        raise UnapprovedModelError(cleaned, provider=provider)
    return cleaned


def is_audit_model_approved(model_name: str, app_settings: Settings = default_settings) -> bool:
    """Check whether ``model_name`` is permitted by Phase 3 ``approved_audit_model_names``."""
    try:
        cleaned = normalize_model_name(model_name)
    except ValueError:
        return False
    configured = {
        entry.strip()
        for entry in app_settings.approved_audit_model_names
        if isinstance(entry, str) and entry.strip()
    }
    return cleaned in configured


def build_ai_config(app_settings: Settings = default_settings) -> AIConfig:
    """Construct an immutable ``AIConfig`` from centralized application settings."""
    try:
        provider = AIProviderName(app_settings.ai_provider.strip().lower())
    except ValueError as exc:
        raise AIConfigurationError(
            f"Unsupported AI provider '{app_settings.ai_provider}'."
        ) from exc

    secret_key = (
        SecretStr(app_settings.gemini_api_key)
        if app_settings.gemini_api_key is not None and app_settings.gemini_api_key.strip()
        else None
    )

    try:
        return AIConfig(
            provider=provider,
            gemini_api_key=secret_key,
            default_model=app_settings.ai_default_model,
            approved_models=tuple(app_settings.ai_approved_models),
            request_timeout_seconds=app_settings.ai_request_timeout_seconds,
            max_retries=app_settings.ai_max_retries,
            retry_base_delay_seconds=app_settings.ai_retry_base_delay_seconds,
            retry_max_delay_seconds=app_settings.ai_retry_max_delay_seconds,
            temperature=app_settings.ai_temperature,
            max_output_tokens=app_settings.ai_max_output_tokens,
            telemetry_enabled=app_settings.ai_telemetry_enabled,
        )
    except ValueError as exc:
        raise AIConfigurationError(f"Invalid AI configuration: {exc}") from exc


def error_code_to_outcome(code: AIErrorCode) -> str:
    """Map an AIErrorCode to its corresponding AIExecutionOutcome string."""
    mapping = {
        AIErrorCode.TIMEOUT: "TIMEOUT",
        AIErrorCode.RATE_LIMITED: "RATE_LIMITED",
        AIErrorCode.AUTH_FAILURE: "AUTH_FAILURE",
        AIErrorCode.PROVIDER_UNAVAILABLE: "PROVIDER_UNAVAILABLE",
        AIErrorCode.INVALID_STRUCTURED_OUTPUT: "INVALID_OUTPUT",
        AIErrorCode.UNAPPROVED_MODEL: "UNAPPROVED_MODEL",
        AIErrorCode.CONFIGURATION_ERROR: "CONFIG_ERROR",
        AIErrorCode.INVALID_REQUEST: "CONFIG_ERROR",
        AIErrorCode.PROMPT_NOT_FOUND: "CONFIG_ERROR",
        AIErrorCode.PROMPT_RENDER_ERROR: "CONFIG_ERROR",
        AIErrorCode.INTERNAL_FAILURE: "INTERNAL_FAILURE",
    }
    return mapping[code]
