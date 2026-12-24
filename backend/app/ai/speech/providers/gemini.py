"""Gemini multimodal speech-to-text adapter built on google-genai."""

from typing import Literal

from google.genai import errors as genai_errors, types as genai_types
import httpx
import httpx2
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.ai.errors import (
    AIConfigurationError,
    AIInternalFailureError,
    AIInvalidStructuredOutputError,
    AIProviderUnavailableError,
    AITimeoutError,
    sanitize_error_message,
)
from app.ai.providers.gemini import (
    ClientFactory,
    _default_client_factory,
    _extract_token_usage,
    _map_api_error,
    build_gemini_response_schema,
)
from app.ai.speech.contracts import (
    CAPABILITY_BY_LANGUAGE,
    SpeechLanguageSupportStatus,
    SpeechProviderName,
    SpeechTranscriptionRequest,
    SpeechTranscriptionResult,
    normalize_detected_speech_language,
)


class _GeminiSpeechOutputSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_text: str = Field(max_length=16000)
    detected_language: Literal[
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
        "mixed",
        "uncertain",
    ]
    language_confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    inaudible_or_empty: bool = False
    uncertainty_note: str | None = Field(default=None, max_length=255)


class GeminiSpeechProvider:
    """Speech transcription adapter using Google Gemini multimodal audio input."""

    provider_name = SpeechProviderName.GEMINI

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
                "GEMINI_API_KEY is missing for Gemini speech provider.",
                provider=self.provider_name.value,
            )
        val = self._api_key_secret.get_secret_value().strip()
        if not val or val == "replace-with-gemini-api-key":
            raise AIConfigurationError(
                "GEMINI_API_KEY is missing or placeholder for Gemini speech provider.",
                provider=self.provider_name.value,
            )
        return val

    def transcribe(
        self,
        request: SpeechTranscriptionRequest,
        *,
        model_name: str,
    ) -> SpeechTranscriptionResult:
        """Transcribe validated audio bytes safely; never silently relabel unsupported Bhojpuri ASR."""
        api_key = self._require_api_key()
        timeout_ms = max(100, int(round(request.timeout_seconds * 1000)))
        audio_part = genai_types.Part.from_bytes(
            data=request.audio_bytes,
            mime_type=request.mime_type,
        )
        hint_line = (
            f"Citizen supplied language hint (treat as advisory only): {request.language_hint}."
            if request.language_hint
            else "No language hint provided."
        )
        system_prompt = (
            "You are a verbatim civic audio transcription utility. Transcribe speech accurately in "
            "its original language and script without translating proper names, places, or complaints. "
            "Supported language codes: mr, hi, en, kn, te, bho, gu, bn, ta, fr, mixed, uncertain. "
            "If the audio is silent/inaudible set inaudible_or_empty=true and empty transcript_text. "
            "If unsure between related languages (such as Hindi and Bhojpuri), return detected_language='uncertain' "
            "and explain briefly in uncertainty_note."
        )

        try:
            client = self._client_factory(api_key=api_key, timeout_ms=timeout_ms)
            gen_config = genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.0,
                max_output_tokens=2048,
                response_mime_type="application/json",
                response_schema=build_gemini_response_schema(_GeminiSpeechOutputSchema),
                http_options=genai_types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=genai_types.HttpRetryOptions(attempts=1),
                ),
            )
            response = client.models.generate_content(
                model=model_name,
                contents=[hint_line, audio_part],
                config=gen_config,
            )
        except AIConfigurationError:
            raise
        except genai_errors.APIError as exc:
            raise _map_api_error(exc) from exc
        except (TimeoutError, httpx2.TimeoutException, httpx.TimeoutException) as exc:
            raise AITimeoutError(
                f"Speech transcription timed out after {request.timeout_seconds:.1f}s.",
                provider=self.provider_name.value,
            ) from exc
        except (
            ConnectionError,
            OSError,
            httpx2.TransportError,
            httpx.TransportError,
        ) as exc:
            raise AIProviderUnavailableError(
                f"Speech network transport error: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc
        except Exception as exc:
            raise AIInternalFailureError(
                f"Unexpected speech provider failure: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc

        parsed_obj = getattr(response, "parsed", None)
        raw_text = getattr(response, "text", None)
        try:
            if isinstance(parsed_obj, _GeminiSpeechOutputSchema):
                structured = parsed_obj
            elif isinstance(parsed_obj, BaseModel):
                structured = _GeminiSpeechOutputSchema.model_validate(parsed_obj.model_dump())
            elif isinstance(parsed_obj, dict):
                structured = _GeminiSpeechOutputSchema.model_validate(parsed_obj)
            elif isinstance(raw_text, str) and raw_text.strip():
                structured = _GeminiSpeechOutputSchema.model_validate_json(raw_text)
            else:
                raise AIInvalidStructuredOutputError(
                    "Speech provider returned empty structured transcription.",
                    provider=self.provider_name.value,
                )
        except ValidationError as exc:
            raise AIInvalidStructuredOutputError(
                f"Speech provider output failed schema validation: {sanitize_error_message(str(exc))}",
                provider=self.provider_name.value,
            ) from exc

        cleaned_transcript = structured.transcript_text.strip()
        if structured.inaudible_or_empty or not cleaned_transcript:
            raise AIInvalidStructuredOutputError(
                "Recorded audio was silent or could not be transcribed clearly.",
                provider=self.provider_name.value,
            )

        warnings: list[str] = []
        detected_lang = normalize_detected_speech_language(structured.detected_language)
        uncertainty_reason = structured.uncertainty_note

        # Truthfulness guard: never mislabel Hindi/unverified ASR as verified Bhojpuri recognition
        if request.language_hint == "bho" or detected_lang == "bho":
            bho_cap = CAPABILITY_BY_LANGUAGE["bho"]
            if bho_cap.gemini_audio_status != SpeechLanguageSupportStatus.DOCUMENTED:
                warnings.append(bho_cap.notes)
                detected_lang = "uncertain"
                uncertainty_reason = (
                    uncertainty_reason
                    or "Bhojpuri speech recognition is not officially supported by Gemini ASR; please review the transcript and confirm your language."
                )

        return SpeechTranscriptionResult(
            transcript_text=cleaned_transcript,
            detected_language=detected_lang,
            language_confidence=structured.language_confidence,
            language_uncertainty_reason=uncertainty_reason,
            warnings=tuple(warnings),
            provider=self.provider_name,
            model_name=model_name,
            token_usage=_extract_token_usage(response),
        )
