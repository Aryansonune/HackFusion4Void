"""Phase 4.6 Stage 4 tests: optional, PII-safe, failure-isolated Langfuse observability sink."""

from datetime import datetime, timezone
import logging

import pytest

from app.ai.contracts import (
    AIExecutionOutcome,
    AIProviderName,
    AITelemetryRecord,
    AgentExecutionMetadata,
    TokenUsage,
)
from app.ai.observability import (
    ALLOWED_TRACE_METADATA_KEYS,
    LangfuseConfig,
    LangfuseTelemetrySink,
    build_langfuse_config,
    build_langfuse_trace_url,
    build_safe_trace_payload,
    create_configured_telemetry_tracker,
    filter_allowlisted_metadata,
)
from app.ai.telemetry import AITelemetryTracker
from app.models.audit_log import AuditAgentName


def _sample_record(*, correlation_id: str = "corr-1234-5678-abcd", grievance_id: str | None = "g-1") -> AITelemetryRecord:
    return AITelemetryRecord(
        provider=AIProviderName.MOCK,
        model_name="gemini-2.5-flash",
        agent_name=AuditAgentName.CLASSIFICATION_AGENT,
        prompt_id="triage.classify_and_route",
        prompt_version="v1",
        outcome=AIExecutionOutcome.SUCCESS,
        latency_ms=123,
        attempt_count=1,
        retry_count=0,
        token_usage=TokenUsage(prompt_tokens=40, completion_tokens=20, total_tokens=60),
        correlation_id=correlation_id,
        grievance_id=grievance_id,
        recorded_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )


def _sample_exec_meta(correlation_id: str = "corr-1234-5678-abcd") -> AgentExecutionMetadata:
    return AgentExecutionMetadata(
        agent_name=AuditAgentName.CLASSIFICATION_AGENT,
        correlation_id=correlation_id,
        grievance_id="g-1",
        prompt_id="triage.classify_and_route",
        prompt_version="v1",
    )


def test_disabled_and_missing_credentials_make_zero_calls() -> None:
    factory_called = False

    def _boom_factory(_cfg: LangfuseConfig):
        nonlocal factory_called
        factory_called = True
        raise AssertionError("Factory must not be called when disabled or unconfigured!")

    sink_disabled = LangfuseTelemetrySink(
        LangfuseConfig(enabled=False, public_key="pk", secret_key="sk", base_url="https://lf.local"),
        client_factory=_boom_factory,
    )
    sink_disabled(_sample_record())
    assert sink_disabled.flush() is False
    assert factory_called is False

    sink_missing_creds = LangfuseTelemetrySink(
        LangfuseConfig(enabled=True, public_key="pk", secret_key=None, base_url="https://lf.local"),
        client_factory=_boom_factory,
    )
    sink_missing_creds(_sample_record())
    assert factory_called is False

    # Default app settings keep Langfuse disabled
    assert build_langfuse_config().enabled is False


def test_sdk_unavailable_and_init_failure_degrade_gracefully(caplog: pytest.LogCaptureFixture) -> None:
    def _missing_sdk(_cfg: LangfuseConfig):
        raise ModuleNotFoundError("No module named 'langfuse'")

    secret = "sk-lf-TOPSECRETVALUE-DO-NOT-LOG"
    cfg = LangfuseConfig(enabled=True, public_key="pk-lf-test", secret_key=secret, base_url="https://lf.local")
    sink = LangfuseTelemetrySink(cfg, client_factory=_missing_sdk)

    with caplog.at_level(logging.WARNING, logger="app.ai.observability"):
        sink(_sample_record())
        sink(_sample_record())  # Must stay failed-safe without retrying every call

    assert sink.is_active is False
    assert secret not in caplog.text
    assert "langfuse_init_failed" in caplog.text


def test_network_and_flush_failures_never_break_telemetry_or_existing_sinks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    seen_by_existing_sink: list[str] = []

    class _FailingClient:
        def trace(self, **_kwargs):
            raise ConnectionError("Simulated Langfuse network outage")

        def flush(self):
            raise TimeoutError("Simulated flush timeout")

    secret = "sk-lf-ANOTHER-SECRET-999"
    cfg = LangfuseConfig(enabled=True, public_key="pk-lf-test", secret_key=secret, base_url="https://lf.local")
    tracker = AITelemetryTracker(enabled=True)
    tracker.register_sink(lambda rec: seen_by_existing_sink.append(rec.correlation_id or ""))
    sink = LangfuseTelemetrySink(cfg, client_factory=lambda _c: _FailingClient())
    tracker.register_sink(sink)

    with caplog.at_level(logging.WARNING, logger="app.ai.observability"):
        warnings = tracker.record(
            provider=AIProviderName.MOCK,
            model_name="gemini-2.5-flash",
            execution=_sample_exec_meta("corr-abc-1234"),
            outcome=AIExecutionOutcome.SUCCESS,
            latency_ms=50,
            attempt_count=1,
        )
        flushed = sink.flush()

    assert warnings == []  # Isolated inside LangfuseTelemetrySink
    assert flushed is False
    assert seen_by_existing_sink == ["corr-abc-1234"]
    assert len(tracker.records) == 1
    assert secret not in caplog.text
    assert "langfuse_export_failed" in caplog.text
    assert "langfuse_flush_failed" in caplog.text


def test_allowlist_pii_exclusion_and_sensitive_identity_hiding_suppression() -> None:
    exported_calls: list[dict] = []

    class _FakeClient:
        def trace(self, **kwargs):
            exported_calls.append(kwargs)

        def flush(self):
            pass

    rec = _sample_record(correlation_id="corr-safe-9876")
    # Sensitive or identity-hiding grievance MUST be dropped completely
    assert build_safe_trace_payload(rec, policy_sensitive=True) is None
    assert build_safe_trace_payload(rec, policy_identity_hiding=True) is None

    # Allowlist strips any unexpected / PII keys
    filtered = filter_allowlisted_metadata(
        {
            "operation_name": "ai.classification_agent",
            "citizen_name": "Ravi Demo",
            "phone": "9876543210",
            "email": "citizen@example.com",
            "complaint_text": "Exposed live wire near school",
            "raw_prompt": "secret prompt text",
            "aadhaar": "123456789012",
            "pan": "ABCDE1234F",
            "access_token": "Bearer eyJ...",
        }
    )
    assert set(filtered.keys()) == {"operation_name"}
    assert set(build_safe_trace_payload(rec).keys()).issubset(ALLOWED_TRACE_METADATA_KEYS)

    # Sink with policy_resolver skips sensitive records and exports safe ones with correlation_id
    cfg = LangfuseConfig(enabled=True, public_key="pk-lf", secret_key="sk-lf", base_url="https://lf.local")
    flag = {"sensitive": True}
    tracker, sink = create_configured_telemetry_tracker(
        enabled=True,
        client_factory=lambda _c: _FakeClient(),
        policy_resolver=lambda _r: (flag["sensitive"], False),
    )
    sink._config = cfg  # inject test config cleanly

    tracker.record(
        provider=AIProviderName.MOCK,
        model_name="gemini-2.5-flash",
        execution=_sample_exec_meta("corr-blocked-01"),
        outcome=AIExecutionOutcome.SUCCESS,
        latency_ms=10,
        attempt_count=1,
    )
    assert exported_calls == []

    flag["sensitive"] = False
    tracker.record(
        provider=AIProviderName.MOCK,
        model_name="gemini-2.5-flash",
        execution=_sample_exec_meta("corr-allowed-02"),
        outcome=AIExecutionOutcome.SUCCESS,
        latency_ms=22,
        attempt_count=1,
    )
    assert len(exported_calls) == 1
    assert exported_calls[0]["id"] == "corr-allowed-02"
    assert exported_calls[0]["metadata"]["correlation_id"] == "corr-allowed-02"
    assert "grievance_id" not in exported_calls[0]["metadata"]
    assert sink.flush() is True


def test_trace_url_requires_authorization_and_configuration() -> None:
    cfg_on = LangfuseConfig(enabled=True, public_key="pk", secret_key="sk", base_url="https://lf.example.com/")
    cfg_off = LangfuseConfig(enabled=False, public_key="pk", secret_key="sk", base_url="https://lf.example.com/")

    assert build_langfuse_trace_url("trace-12345678", config=cfg_on, authorized=True) == (
        "https://lf.example.com/trace/trace-12345678"
    )
    assert build_langfuse_trace_url("trace-12345678", config=cfg_on, authorized=False) is None
    assert build_langfuse_trace_url("trace-12345678", config=cfg_off, authorized=True) is None
    assert build_langfuse_trace_url("../../admin", config=cfg_on, authorized=True) is None
