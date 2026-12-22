"""Speech-to-text contracts, language capability matrix, and provider protocol."""

from enum import Enum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.ai.contracts import TokenUsage
from app.models.intake_draft import INTAKE_LANGUAGE_CODES


class SpeechProviderName(str, Enum):
    """Supported speech-to-text provider identifiers."""

    GEMINI = "gemini"
    MOCK = "mock"


class SpeechLanguageSupportStatus(str, Enum):
    """Honest documentation classification for per-language speech recognition support."""

    DOCUMENTED = "DOCUMENTED"
    EXPERIMENTAL = "EXPERIMENTAL"
    UNSUPPORTED = "UNSUPPORTED"


class SpeechLanguageCapability(BaseModel):
    """Evidence-backed speech recognition capability record for one language."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    language_code: Literal[
        "mr",
        "hi",
        "en",
        "kn",
        "te",
        "bho",
        "gu",
        "bn",
        "ta",
        "fr",
    ]
    language_name: str
    gemini_audio_status: SpeechLanguageSupportStatus
    notes: str


GEMINI_SPEECH_LANGUAGE_CAPABILITIES: tuple[SpeechLanguageCapability, ...] = (
    SpeechLanguageCapability(
        language_code="mr",
        language_name="Marathi",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio; accuracy on rural dialects depends on audio clarity.",
    ),
    SpeechLanguageCapability(
        language_code="hi",
        language_name="Hindi",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio including Hinglish code-switching.",
    ),
    SpeechLanguageCapability(
        language_code="en",
        language_name="English",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented including Indian English accents.",
    ),
    SpeechLanguageCapability(
        language_code="kn",
        language_name="Kannada",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio; unmeasured locally without live audio eval set.",
    ),
    SpeechLanguageCapability(
        language_code="te",
        language_name="Telugu",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio; unmeasured locally without live audio eval set.",
    ),
    SpeechLanguageCapability(
        language_code="bho",
        language_name="Bhojpuri",
        gemini_audio_status=SpeechLanguageSupportStatus.UNSUPPORTED,
        notes=(
            "Not listed as an officially supported speech recognition language in Gemini audio docs. "
            "Must never silently relabel Hindi ASR output as verified Bhojpuri recognition."
        ),
    ),
    SpeechLanguageCapability(
        language_code="gu",
        language_name="Gujarati",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio.",
    ),
    SpeechLanguageCapability(
        language_code="bn",
        language_name="Bengali",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio.",
    ),
    SpeechLanguageCapability(
        language_code="ta",
        language_name="Tamil",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio.",
    ),
    SpeechLanguageCapability(
        language_code="fr",
        language_name="French",
        gemini_audio_status=SpeechLanguageSupportStatus.DOCUMENTED,
        notes="Officially documented for Gemini multimodal audio.",
    ),
)

CAPABILITY_BY_LANGUAGE: dict[str, SpeechLanguageCapability] = {
    cap.language_code: cap for cap in GEMINI_SPEECH_LANGUAGE_CAPABILITIES
}


class AudioValidationResult(BaseModel):
    """Metadata produced after binary content & bounds validation (contains zero raw audio)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detected_mime_type: str = Field(min_length=5, max_length=64)
    size_bytes: int = Field(ge=1)
    duration_seconds: float | None = Field(default=None, ge=0.0)


class SpeechTranscriptionRequest(BaseModel):
    """Provider-independent input payload to transcribe a validated audio sample."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    audio_bytes: bytes = Field(min_length=1, repr=False)
    mime_type: str = Field(min_length=5, max_length=64)
    language_hint: str | None = Field(default=None, max_length=16)
    timeout_seconds: float = Field(default=20.0, ge=0.5, le=120.0)


class SpeechTranscriptionResult(BaseModel):
    """Validated transcript and honest language uncertainty metadata returned by SpeechProvider."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_text: str = Field(min_length=1, max_length=16000)
    detected_language: str = Field(min_length=2, max_length=16)
    language_confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    language_uncertainty_reason: str | None = Field(default=None, max_length=255)
    warnings: tuple[str, ...] = ()
    provider: SpeechProviderName
    model_name: str = Field(min_length=2, max_length=64)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)


def normalize_detected_speech_language(raw_code: str | None) -> str:
    """Clamp unrecognized or invalid provider codes safely to 'uncertain'."""
    if not isinstance(raw_code, str):
        return "uncertain"
    cleaned = raw_code.strip().lower()
    if cleaned in INTAKE_LANGUAGE_CODES:
        return cleaned
    return "uncertain"


class SpeechProvider(Protocol):
    """Protocol implemented by deterministic mock and live speech-to-text adapters."""

    provider_name: SpeechProviderName

    def transcribe(
        self,
        request: SpeechTranscriptionRequest,
        *,
        model_name: str,
    ) -> SpeechTranscriptionResult:
        """Transcribe validated audio bytes into normalized transcript + language metadata."""
        ...
