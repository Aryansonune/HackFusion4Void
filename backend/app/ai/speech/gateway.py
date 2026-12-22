"""Provider-independent SpeechGateway enforcing audio validation, allowlists, and retries."""

from collections.abc import Callable
import time

from app.ai.config import AIConfig, build_ai_config, error_code_to_outcome, require_approved_model
from app.ai.contracts import (
    AIExecutionOutcome,
    AIProviderName,
    AgentExecutionMetadata,
    RedactionMode,
)
from app.ai.errors import (
    AIConfigurationError,
    AIGatewayError,
    RETRYABLE_AI_ERROR_CODES,
    sanitize_error_message,
)
from app.ai.gateway import normalize_exception
from app.ai.speech.audio_validation import temporary_audio_file, validate_audio_upload
from app.ai.speech.contracts import (
    AudioValidationResult,
    SpeechProvider,
    SpeechProviderName,
    SpeechTranscriptionRequest,
    SpeechTranscriptionResult,
)
from app.ai.speech.providers import GeminiSpeechProvider, MockSpeechProvider
from app.ai.telemetry import AITelemetryTracker
from app.config import Settings, settings as default_settings
from app.models.audit_log import AuditAgentName


def build_default_speech_provider(
    app_settings: Settings = default_settings,
    ai_config: AIConfig | None = None,
) -> SpeechProvider:
    cfg = ai_config or build_ai_config(app_settings)
    mode = app_settings.speech_provider.strip().lower()
    if mode == SpeechProviderName.MOCK.value:
        return MockSpeechProvider()
    if mode == SpeechProviderName.GEMINI.value:
        return GeminiSpeechProvider(api_key=cfg.gemini_api_key)
    raise AIConfigurationError(f"Unsupported speech provider '{mode}'.")


class SpeechGateway:
    """Orchestrates validated audio uploads, fail-closed allowlists, temp cleanup, and retries."""

    def __init__(
        self,
        *,
        app_settings: Settings = default_settings,
        ai_config: AIConfig | None = None,
        provider: SpeechProvider | None = None,
        telemetry: AITelemetryTracker | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.app_settings = app_settings
        self.ai_config = ai_config or build_ai_config(app_settings)
        self.provider = provider or build_default_speech_provider(app_settings, self.ai_config)
        self.telemetry = telemetry or AITelemetryTracker(enabled=self.ai_config.telemetry_enabled)
        self._sleep = sleep_fn or time.sleep

    def transcribe_upload(
        self,
        *,
        audio_bytes: bytes,
        claimed_content_type: str | None,
        language_hint: str | None = None,
        claimed_duration_seconds: float | None = None,
        model_name: str | None = None,
        correlation_id: str | None = None,
        draft_id: str | None = None,
    ) -> tuple[SpeechTranscriptionResult, AudioValidationResult, int]:
        """Validate audio, materialize short-lived temp file if needed, and transcribe safely."""
        started = time.perf_counter()
        requested_model = model_name or self.app_settings.speech_model_name
        ai_provider_label = AIProviderName(self.provider.provider_name.value)
        exec_meta = AgentExecutionMetadata(
            agent_name=AuditAgentName.INTAKE_AGENT,
            correlation_id=correlation_id,
            grievance_id=draft_id,
            prompt_id="intake.speech_transcribe",
            prompt_version="v1",
            redaction_mode=RedactionMode.STANDARD,
        )

        validation = validate_audio_upload(
            audio_bytes=audio_bytes,
            claimed_content_type=claimed_content_type,
            max_audio_bytes=self.app_settings.speech_max_audio_bytes,
            max_duration_seconds=self.app_settings.speech_max_duration_seconds,
            claimed_duration_seconds=claimed_duration_seconds,
        )

        try:
            approved_model = require_approved_model(
                requested_model,
                self.ai_config,
                provider=self.provider.provider_name.value,
            )
        except AIGatewayError as exc:
            elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
            self.telemetry.record(
                provider=ai_provider_label,
                model_name=sanitize_error_message(requested_model, fallback="unknown")[:64],
                execution=exec_meta,
                outcome=AIExecutionOutcome(error_code_to_outcome(exc.code)),
                latency_ms=elapsed_ms,
                attempt_count=1,
            )
            raise

        request = SpeechTranscriptionRequest(
            audio_bytes=audio_bytes,
            mime_type=validation.detected_mime_type,
            language_hint=language_hint.strip().lower() if language_hint else None,
            timeout_seconds=self.app_settings.speech_timeout_seconds,
        )

        max_attempts = 1 + self.ai_config.max_retries
        with temporary_audio_file(audio_bytes, mime_type=validation.detected_mime_type):
            for attempt_idx in range(max_attempts):
                attempt_num = attempt_idx + 1
                try:
                    result = self.provider.transcribe(request, model_name=approved_model)
                except Exception as exc:
                    gateway_err, _ = normalize_exception(
                        exc,
                        provider=ai_provider_label,
                        attempt_count=attempt_num,
                    )
                    should_retry = (
                        gateway_err.retryable
                        and gateway_err.code in RETRYABLE_AI_ERROR_CODES
                        and attempt_num < max_attempts
                    )
                    if should_retry:
                        delay = min(
                            self.ai_config.retry_max_delay_seconds,
                            max(0.0, self.ai_config.retry_base_delay_seconds * (2**attempt_idx)),
                        )
                        if delay > 0:
                            self._sleep(delay)
                        continue
                    elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
                    self.telemetry.record(
                        provider=ai_provider_label,
                        model_name=approved_model,
                        execution=exec_meta,
                        outcome=AIExecutionOutcome(error_code_to_outcome(gateway_err.code)),
                        latency_ms=elapsed_ms,
                        attempt_count=attempt_num,
                    )
                    raise gateway_err from exc

                elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
                self.telemetry.record(
                    provider=ai_provider_label,
                    model_name=approved_model,
                    execution=exec_meta,
                    outcome=AIExecutionOutcome.SUCCESS,
                    latency_ms=elapsed_ms,
                    attempt_count=attempt_num,
                    token_usage=result.token_usage,
                )
                return result, validation, attempt_num

        raise RuntimeError("Unreachable speech retry loop exit")  # pragma: no cover
