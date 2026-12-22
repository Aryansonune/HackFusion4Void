"""Deterministic zero-network Mock Speech provider for Phase 4.2 offline testing."""

from collections import deque
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from app.ai.contracts import TokenUsage
from app.ai.errors import AIInvalidStructuredOutputError
from app.ai.speech.contracts import (
    CAPABILITY_BY_LANGUAGE,
    SpeechLanguageSupportStatus,
    SpeechProviderName,
    SpeechTranscriptionRequest,
    SpeechTranscriptionResult,
    normalize_detected_speech_language,
)


@dataclass(frozen=True)
class MockSpeechStep:
    """Scripted outcome returned or raised by ``MockSpeechProvider``."""

    transcript_text: str | None = None
    detected_language: str = "en"
    language_confidence: float = 0.9
    language_uncertainty_reason: str | None = None
    exception: Exception | None = None
    prompt_tokens: int = 20
    completion_tokens: int = 10


class MockSpeechCallRecord(BaseModel):
    """Non-audio-leaking call record for offline verification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    call_index: int
    model_name: str
    mime_type: str
    byte_length: int
    language_hint: str | None


class MockSpeechProvider:
    """Deterministic speech provider requiring zero live API keys or network calls."""

    provider_name = SpeechProviderName.MOCK

    def __init__(self, *, scripted_steps: list[MockSpeechStep] | None = None) -> None:
        self._steps: deque[MockSpeechStep] = deque(scripted_steps or [])
        self.calls: list[MockSpeechCallRecord] = []

    def enqueue(self, step: MockSpeechStep) -> None:
        self._steps.append(step)

    def transcribe(
        self,
        request: SpeechTranscriptionRequest,
        *,
        model_name: str,
    ) -> SpeechTranscriptionResult:
        self.calls.append(
            MockSpeechCallRecord(
                call_index=len(self.calls) + 1,
                model_name=model_name,
                mime_type=request.mime_type,
                byte_length=len(request.audio_bytes),
                language_hint=request.language_hint,
            )
        )

        if self._steps:
            step = self._steps.popleft()
            if step.exception is not None:
                raise step.exception
            cleaned = (step.transcript_text or "").strip()
            if not cleaned:
                raise AIInvalidStructuredOutputError(
                    "Audio was silent or produced an empty transcript.",
                    provider=self.provider_name.value,
                )
            warnings: list[str] = []
            resolved_lang = normalize_detected_speech_language(step.detected_language)
            reason = step.language_uncertainty_reason
            if request.language_hint == "bho":
                cap = CAPABILITY_BY_LANGUAGE.get("bho")
                if cap and cap.gemini_audio_status == SpeechLanguageSupportStatus.UNSUPPORTED:
                    warnings.append(cap.notes)
                    if resolved_lang == "hi":
                        resolved_lang = "uncertain"
                        reason = (
                            reason
                            or "Bhojpuri speech recognition is not officially verified; review transcript and confirm language manually."
                        )
            return SpeechTranscriptionResult(
                transcript_text=cleaned,
                detected_language=resolved_lang,
                language_confidence=step.language_confidence,
                language_uncertainty_reason=reason,
                warnings=tuple(warnings),
                provider=self.provider_name,
                model_name=model_name,
                token_usage=TokenUsage(
                    prompt_tokens=step.prompt_tokens,
                    completion_tokens=step.completion_tokens,
                    total_tokens=step.prompt_tokens + step.completion_tokens,
                ),
            )

        raise AIInvalidStructuredOutputError(
            "MockSpeechProvider has no scripted transcription steps remaining.",
            provider=self.provider_name.value,
        )
