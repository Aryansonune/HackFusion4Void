"""Optional, failure-isolated Langfuse observability sink for Phase 4.6 Stage 4.

Extends the existing ``AITelemetryTracker.register_sink`` interface without
replacing it and without introducing a mandatory runtime dependency.

Strict privacy guarantees:
- Explicit allowlist only (never exports arbitrary payloads or raw prompts).
- Drops exports completely when ``policy_sensitive`` or ``policy_identity_hiding`` is True.
- Disabled by default (zero network calls when disabled or unconfigured).
- Never logs secrets, API keys, or citizen PII; never breaks grievance processing.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import importlib
import logging
import re
from typing import Any

from app.ai.contracts import AITelemetryRecord
from app.ai.telemetry import AITelemetryTracker
from app.config import Settings, settings as default_settings

logger = logging.getLogger("app.ai.observability")

_SAFE_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_SAFE_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

# Closed allowlist of keys permitted in exported Langfuse trace metadata.
ALLOWED_TRACE_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "operation_name",
        "provider",
        "model_name",
        "agent_name",
        "prompt_id",
        "prompt_version",
        "outcome",
        "latency_ms",
        "attempt_count",
        "retry_count",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "correlation_id",
        "environment",
        "recorded_at",
    }
)


@dataclass(frozen=True)
class LangfuseConfig:
    """Typed non-leaky configuration snapshot for optional Langfuse export."""

    enabled: bool = False
    public_key: str | None = None
    secret_key: str | None = None
    base_url: str | None = None
    environment: str = "development"

    @property
    def is_configured(self) -> bool:
        return bool(
            self.enabled
            and self.public_key
            and self.public_key.strip()
            and self.secret_key
            and self.secret_key.strip()
            and self.base_url
            and self.base_url.strip()
        )


def build_langfuse_config(app_settings: Settings | None = None) -> LangfuseConfig:
    cfg = app_settings or default_settings
    return LangfuseConfig(
        enabled=bool(cfg.langfuse_enabled),
        public_key=cfg.langfuse_public_key,
        secret_key=cfg.langfuse_secret_key,
        base_url=cfg.langfuse_base_url,
        environment=cfg.langfuse_environment,
    )


def _sanitize_correlation_id(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if _SAFE_CORRELATION_ID_RE.match(cleaned) else None


def build_safe_trace_payload(
    record: AITelemetryRecord,
    *,
    environment: str = "development",
    policy_sensitive: bool = False,
    policy_identity_hiding: bool = False,
) -> dict[str, Any] | None:
    """Build an explicitly allowlisted, PII-free metadata dictionary for Langfuse export.

    Returns ``None`` for sensitive or identity-hiding grievances so no trace
    metadata can leak citizen identity or protected case activity.
    """
    if policy_sensitive or policy_identity_hiding:
        return None

    candidate: dict[str, Any] = {
        "operation_name": f"ai.{record.agent_name.value}",
        "provider": record.provider.value,
        "model_name": record.model_name,
        "agent_name": record.agent_name.value,
        "prompt_id": record.prompt_id,
        "prompt_version": record.prompt_version,
        "outcome": record.outcome.value,
        "latency_ms": int(max(0, record.latency_ms)),
        "attempt_count": int(max(1, record.attempt_count)),
        "retry_count": int(max(0, record.retry_count)),
        "prompt_tokens": int(max(0, record.token_usage.prompt_tokens)),
        "completion_tokens": int(max(0, record.token_usage.completion_tokens)),
        "total_tokens": int(max(0, record.token_usage.total_tokens)),
        "correlation_id": _sanitize_correlation_id(record.correlation_id),
        "environment": environment.strip()[:64] if environment else "development",
        "recorded_at": record.recorded_at.isoformat(),
    }
    return {k: v for k, v in candidate.items() if k in ALLOWED_TRACE_METADATA_KEYS}


def filter_allowlisted_metadata(raw_metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Drop every key outside ``ALLOWED_TRACE_METADATA_KEYS`` (defense-in-depth)."""
    return {k: v for k, v in raw_metadata.items() if k in ALLOWED_TRACE_METADATA_KEYS}


def build_langfuse_trace_url(
    trace_id: str | None,
    *,
    config: LangfuseConfig,
    authorized: bool = False,
) -> str | None:
    """Return a Langfuse trace URL only when explicitly configured and caller is authorized."""
    if not authorized or not config.is_configured or not trace_id or not config.base_url:
        return None
    cleaned_id = trace_id.strip()
    if not _SAFE_TRACE_ID_RE.match(cleaned_id):
        return None
    base = config.base_url.strip().rstrip("/")
    if not base.startswith(("https://", "http://")):
        return None
    return f"{base}/trace/{cleaned_id}"


def _default_client_factory(config: LangfuseConfig) -> Any:
    """Lazily import optional ``langfuse`` SDK and construct client instance."""
    mod = importlib.import_module("langfuse")
    client_cls = getattr(mod, "Langfuse")
    return client_cls(
        public_key=config.public_key,
        secret_key=config.secret_key,
        host=config.base_url,
    )


class LangfuseTelemetrySink:
    """Failure-isolated sink compatible with ``AITelemetryTracker.register_sink``."""

    def __init__(
        self,
        config: LangfuseConfig,
        *,
        client_factory: Callable[[LangfuseConfig], Any] | None = None,
        policy_resolver: Callable[[AITelemetryRecord], tuple[bool, bool]] | None = None,
    ) -> None:
        self._config = config
        self._client_factory = client_factory or _default_client_factory
        self._policy_resolver = policy_resolver
        self._client: Any | None = None
        self._init_failed = False

    @property
    def is_active(self) -> bool:
        return self._config.is_configured and not self._init_failed

    def _get_client(self) -> Any | None:
        if not self._config.is_configured or self._init_failed:
            return None
        if self._client is not None:
            return self._client
        try:
            self._client = self._client_factory(self._config)
            return self._client
        except Exception as exc:
            self._init_failed = True
            logger.warning("langfuse_init_failed error_type=%s", type(exc).__name__)
            return None

    def __call__(self, record: AITelemetryRecord) -> None:
        if not self._config.is_configured:
            return

        policy_sensitive = False
        policy_identity_hiding = False
        if self._policy_resolver is not None:
            try:
                policy_sensitive, policy_identity_hiding = self._policy_resolver(record)
            except Exception as exc:
                # Fail closed on policy check failure: do not export unverified trace.
                logger.warning("langfuse_policy_check_failed error_type=%s", type(exc).__name__)
                return

        payload = build_safe_trace_payload(
            record,
            environment=self._config.environment,
            policy_sensitive=policy_sensitive,
            policy_identity_hiding=policy_identity_hiding,
        )
        if payload is None:
            return

        client = self._get_client()
        if client is None:
            return

        try:
            client.trace(
                id=payload["correlation_id"],
                name=payload["operation_name"],
                metadata=filter_allowlisted_metadata(payload),
            )
        except Exception as exc:
            logger.warning("langfuse_export_failed error_type=%s", type(exc).__name__)

    def flush(self) -> bool:
        """Safely flush buffered events; returns False cleanly on failure or when disabled."""
        if self._client is None:
            return False
        try:
            self._client.flush()
            return True
        except Exception as exc:
            logger.warning("langfuse_flush_failed error_type=%s", type(exc).__name__)
            return False


def create_configured_telemetry_tracker(
    *,
    enabled: bool = True,
    app_settings: Settings | None = None,
    extra_sinks: tuple[Callable[[AITelemetryRecord], None], ...] = (),
    client_factory: Callable[[LangfuseConfig], Any] | None = None,
    policy_resolver: Callable[[AITelemetryRecord], tuple[bool, bool]] | None = None,
) -> tuple[AITelemetryTracker, LangfuseTelemetrySink]:
    """Create an ``AITelemetryTracker`` with optional failure-isolated Langfuse sink attached."""
    tracker = AITelemetryTracker(enabled=enabled, sinks=extra_sinks)
    sink = LangfuseTelemetrySink(
        build_langfuse_config(app_settings),
        client_factory=client_factory,
        policy_resolver=policy_resolver,
    )
    tracker.register_sink(sink)
    return tracker, sink
