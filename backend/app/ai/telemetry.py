"""Failure-isolated telemetry collection for AI Gateway invocations."""

from collections.abc import Callable
from datetime import datetime, timezone
import logging

from app.ai.contracts import (
    AIExecutionOutcome,
    AIProviderName,
    AITelemetryRecord,
    AgentExecutionMetadata,
    TokenUsage,
)

logger = logging.getLogger("app.ai.telemetry")


TelemetrySink = Callable[[AITelemetryRecord], None]


class AITelemetryTracker:
    """Thread-safe-style / non-blocking telemetry recorder that never breaks AI execution."""

    def __init__(self, *, enabled: bool = True, sinks: tuple[TelemetrySink, ...] = ()) -> None:
        self._enabled = enabled
        self._sinks: list[TelemetrySink] = list(sinks)
        self._records: list[AITelemetryRecord] = []

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def records(self) -> tuple[AITelemetryRecord, ...]:
        """Return recorded non-sensitive telemetry snapshots for verification and diagnostics."""
        return tuple(self._records)

    def register_sink(self, sink: TelemetrySink) -> None:
        """Attach an optional external metrics hook (called with failure isolation)."""
        self._sinks.append(sink)

    def record(
        self,
        *,
        provider: AIProviderName,
        model_name: str,
        execution: AgentExecutionMetadata,
        outcome: AIExecutionOutcome,
        latency_ms: int,
        attempt_count: int,
        token_usage: TokenUsage | None = None,
    ) -> list[str]:
        """Record safe telemetry metrics and invoke sinks; returns non-fatal warning strings."""
        if not self._enabled:
            return []

        warnings: list[str] = []
        record = AITelemetryRecord(
            provider=provider,
            model_name=model_name,
            agent_name=execution.agent_name,
            prompt_id=execution.prompt_id,
            prompt_version=execution.prompt_version,
            outcome=outcome,
            latency_ms=max(0, latency_ms),
            attempt_count=max(1, attempt_count),
            retry_count=max(0, attempt_count - 1),
            token_usage=token_usage or TokenUsage(),
            correlation_id=execution.correlation_id,
            grievance_id=execution.grievance_id,
            recorded_at=datetime.now(timezone.utc),
        )
        self._records.append(record)

        try:
            logger.info(
                "ai_gateway_telemetry provider=%s model=%s agent=%s prompt=%s@%s outcome=%s "
                "latency_ms=%s attempts=%s tokens=%s correlation_id=%s",
                record.provider.value,
                record.model_name,
                record.agent_name.value,
                record.prompt_id,
                record.prompt_version,
                record.outcome.value,
                record.latency_ms,
                record.attempt_count,
                record.token_usage.total_tokens,
                record.correlation_id or "none",
            )
        except Exception as exc:  # pragma: no cover - defensive logging isolation
            warnings.append(f"Telemetry logger warning: {type(exc).__name__}")

        for idx, sink in enumerate(self._sinks):
            try:
                sink(record)
            except Exception as exc:
                warnings.append(f"Telemetry sink #{idx} failed cleanly: {type(exc).__name__}")

        return warnings
