"""Normalized AI execution error hierarchy and safe secret-sanitizing helpers."""

from enum import Enum
import re


_SECRET_FRAGMENT_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{10,}|Bearer\s+[A-Za-z0-9._-]+|api[_-]?key\s*[:=]\s*\S+|key=[A-Za-z0-9_-]{8,})",
    re.IGNORECASE,
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class AIErrorCode(str, Enum):
    """Canonical provider-independent AI error classifications."""

    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILURE = "AUTH_FAILURE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    INVALID_STRUCTURED_OUTPUT = "INVALID_STRUCTURED_OUTPUT"
    UNAPPROVED_MODEL = "UNAPPROVED_MODEL"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"
    PROMPT_NOT_FOUND = "PROMPT_NOT_FOUND"
    PROMPT_RENDER_ERROR = "PROMPT_RENDER_ERROR"
    INTERNAL_FAILURE = "INTERNAL_FAILURE"


RETRYABLE_AI_ERROR_CODES: frozenset[AIErrorCode] = frozenset(
    {
        AIErrorCode.TIMEOUT,
        AIErrorCode.RATE_LIMITED,
        AIErrorCode.PROVIDER_UNAVAILABLE,
    }
)


def sanitize_error_message(raw_message: str | None, *, fallback: str = "AI provider error") -> str:
    """Strip credentials, tokens, and control characters from error strings before exposure or logging."""
    if not raw_message:
        return fallback
    cleaned = _CONTROL_CHAR_RE.sub(" ", str(raw_message)).strip()
    cleaned = _SECRET_FRAGMENT_RE.sub("[REDACTED_SECRET]", cleaned)
    if not cleaned:
        return fallback
    if len(cleaned) > 240:
        return cleaned[:237] + "..."
    return cleaned


class AIGatewayError(Exception):
    """Base exception raised across the Phase 4 AI Core layer."""

    def __init__(
        self,
        *,
        code: AIErrorCode,
        message: str,
        provider: str | None = None,
        http_status: int | None = None,
        retryable: bool | None = None,
    ) -> None:
        self.code = code
        self.safe_message = sanitize_error_message(message, fallback=f"AI error: {code.value}")
        self.provider = provider
        self.http_status = http_status
        self.retryable = code in RETRYABLE_AI_ERROR_CODES if retryable is None else retryable
        super().__init__(self.safe_message)


class AIConfigurationError(AIGatewayError):
    """Non-retryable error when AI runtime configuration or credentials are invalid/missing."""

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        super().__init__(
            code=AIErrorCode.CONFIGURATION_ERROR,
            message=message,
            provider=provider,
            retryable=False,
        )


class UnapprovedModelError(AIGatewayError):
    """Non-retryable fail-closed error when a requested model is not in the approved allowlist."""

    def __init__(self, model_name: str, *, provider: str | None = None) -> None:
        super().__init__(
            code=AIErrorCode.UNAPPROVED_MODEL,
            message=f"Model '{sanitize_error_message(model_name)}' is not in the approved model allowlist.",
            provider=provider,
            retryable=False,
        )


class PromptRegistryError(AIGatewayError):
    """Base non-retryable error for versioned prompt registry lookups and rendering."""

    def __init__(self, *, code: AIErrorCode, message: str) -> None:
        super().__init__(code=code, message=message, retryable=False)


class PromptNotFoundError(PromptRegistryError):
    """Raised when a requested prompt_id or version does not exist in the registry."""

    def __init__(self, prompt_id: str, version: str | None = None) -> None:
        detail = f"Prompt '{prompt_id}'"
        if version is not None:
            detail += f" version '{version}'"
        super().__init__(code=AIErrorCode.PROMPT_NOT_FOUND, message=f"{detail} was not found.")


class PromptRenderError(PromptRegistryError):
    """Raised when prompt variables violate template requirements or contain disallowed data."""

    def __init__(self, message: str) -> None:
        super().__init__(code=AIErrorCode.PROMPT_RENDER_ERROR, message=message)


class InvalidAIRequestError(AIGatewayError):
    """Non-retryable error when caller passes an invalid request contract."""

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        super().__init__(
            code=AIErrorCode.INVALID_REQUEST,
            message=message,
            provider=provider,
            retryable=False,
        )


class AIAuthError(AIGatewayError):
    """Non-retryable provider authentication/authorization failure (401/403)."""

    def __init__(
        self,
        message: str = "Provider authentication failed.",
        *,
        provider: str | None = None,
        http_status: int | None = None,
    ) -> None:
        super().__init__(
            code=AIErrorCode.AUTH_FAILURE,
            message=message,
            provider=provider,
            http_status=http_status,
            retryable=False,
        )


class AIRateLimitError(AIGatewayError):
    """Retryable provider rate-limit / quota exhaustion error (HTTP 429)."""

    def __init__(
        self,
        message: str = "Provider rate limit exceeded.",
        *,
        provider: str | None = None,
        http_status: int | None = 429,
    ) -> None:
        super().__init__(
            code=AIErrorCode.RATE_LIMITED,
            message=message,
            provider=provider,
            http_status=http_status,
            retryable=True,
        )


class AITimeoutError(AIGatewayError):
    """Retryable timeout error raised when provider execution exceeds configured timeout."""

    def __init__(
        self,
        message: str = "Provider request timed out.",
        *,
        provider: str | None = None,
        http_status: int | None = 504,
    ) -> None:
        super().__init__(
            code=AIErrorCode.TIMEOUT,
            message=message,
            provider=provider,
            http_status=http_status,
            retryable=True,
        )


class AIProviderUnavailableError(AIGatewayError):
    """Retryable upstream service/network failure (HTTP 5xx or connection error)."""

    def __init__(
        self,
        message: str = "AI provider temporarily unavailable.",
        *,
        provider: str | None = None,
        http_status: int | None = 503,
    ) -> None:
        super().__init__(
            code=AIErrorCode.PROVIDER_UNAVAILABLE,
            message=message,
            provider=provider,
            http_status=http_status,
            retryable=True,
        )


class AIInvalidStructuredOutputError(AIGatewayError):
    """Non-retryable schema/JSON validation failure on provider output."""

    def __init__(
        self,
        message: str = "Provider returned invalid or schema-noncompliant structured output.",
        *,
        provider: str | None = None,
    ) -> None:
        super().__init__(
            code=AIErrorCode.INVALID_STRUCTURED_OUTPUT,
            message=message,
            provider=provider,
            retryable=False,
        )


class AIInternalFailureError(AIGatewayError):
    """Non-retryable unexpected internal gateway/provider failure."""

    def __init__(self, message: str = "Internal AI execution failure.", *, provider: str | None = None) -> None:
        super().__init__(
            code=AIErrorCode.INTERNAL_FAILURE,
            message=message,
            provider=provider,
            retryable=False,
        )
