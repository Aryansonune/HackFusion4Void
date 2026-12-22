"""Provider-independent Speech-to-Text package for Phase 4.2 voice intake."""

from app.ai.speech.audio_validation import (
    ALLOWED_AUDIO_MIME_TYPES,
    detect_audio_mime_from_bytes,
    temporary_audio_file,
    validate_audio_upload,
)
from app.ai.speech.contracts import (
    CAPABILITY_BY_LANGUAGE,
    GEMINI_SPEECH_LANGUAGE_CAPABILITIES,
    AudioValidationResult,
    SpeechLanguageCapability,
    SpeechLanguageSupportStatus,
    SpeechProvider,
    SpeechProviderName,
    SpeechTranscriptionRequest,
    SpeechTranscriptionResult,
    normalize_detected_speech_language,
)
from app.ai.speech.gateway import SpeechGateway, build_default_speech_provider
from app.ai.speech.providers import (
    GeminiSpeechProvider,
    MockSpeechCallRecord,
    MockSpeechProvider,
    MockSpeechStep,
)

__all__ = [
    "ALLOWED_AUDIO_MIME_TYPES",
    "AudioValidationResult",
    "CAPABILITY_BY_LANGUAGE",
    "GEMINI_SPEECH_LANGUAGE_CAPABILITIES",
    "GeminiSpeechProvider",
    "MockSpeechCallRecord",
    "MockSpeechProvider",
    "MockSpeechStep",
    "SpeechGateway",
    "SpeechLanguageCapability",
    "SpeechLanguageSupportStatus",
    "SpeechProvider",
    "SpeechProviderName",
    "SpeechTranscriptionRequest",
    "SpeechTranscriptionResult",
    "build_default_speech_provider",
    "detect_audio_mime_from_bytes",
    "normalize_detected_speech_language",
    "temporary_audio_file",
    "validate_audio_upload",
]
