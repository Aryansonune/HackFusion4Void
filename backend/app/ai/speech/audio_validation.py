"""Binary audio validation, magic-byte inspection, duration bounds, and safe temp-file cleanup."""

from collections.abc import Iterator
from contextlib import contextmanager
import io
import os
from pathlib import Path
import tempfile
import wave

from app.ai.errors import InvalidAIRequestError
from app.ai.speech.contracts import AudioValidationResult

ALLOWED_AUDIO_MIME_TYPES: frozenset[str] = frozenset(
    {
        "audio/wav",
        "audio/x-wav",
        "audio/mpeg",
        "audio/mp3",
        "audio/ogg",
        "audio/webm",
        "audio/mp4",
        "audio/m4a",
        "audio/x-m4a",
        "audio/flac",
        "audio/aac",
    }
)

MIME_CANONICAL_MAP: dict[str, tuple[str, str]] = {
    "audio/wav": ("audio/wav", ".wav"),
    "audio/x-wav": ("audio/wav", ".wav"),
    "audio/mpeg": ("audio/mpeg", ".mp3"),
    "audio/mp3": ("audio/mp3", ".mp3"),
    "audio/ogg": ("audio/ogg", ".ogg"),
    "audio/webm": ("audio/webm", ".webm"),
    "audio/mp4": ("audio/mp4", ".m4a"),
    "audio/m4a": ("audio/mp4", ".m4a"),
    "audio/x-m4a": ("audio/mp4", ".m4a"),
    "audio/flac": ("audio/flac", ".flac"),
    "audio/aac": ("audio/aac", ".aac"),
}


def detect_audio_mime_from_bytes(audio_bytes: bytes) -> str | None:
    """Inspect magic headers strictly from file bytes (never trusting filename/Content-Type)."""
    if len(audio_bytes) < 4:
        return None
    if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        return "audio/wav"
    if audio_bytes[:4] == b"OggS":
        return "audio/ogg"
    if audio_bytes[:4] == b"fLaC":
        return "audio/flac"
    if audio_bytes[:4] == b"\x1a\x45\xdf\xa3":
        return "audio/webm"
    if len(audio_bytes) >= 12 and audio_bytes[4:8] == b"ftyp":
        return "audio/mp4"
    if audio_bytes[:3] == b"ID3":
        return "audio/mpeg"
    # Unwrapped MPEG ADTS/MP3 sync word check
    if audio_bytes[0] == 0xFF and (audio_bytes[1] & 0xF6) in (0xF0,):
        return "audio/aac"
    if audio_bytes[0] == 0xFF and (audio_bytes[1] & 0xE0) == 0xE0:
        return "audio/mpeg"
    return None


def _extract_wav_duration_seconds(audio_bytes: bytes) -> float:
    """Parse WAV header cleanly and reject corrupt or zero-frame WAV payloads."""
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if frames <= 0 or rate <= 0:
                raise InvalidAIRequestError(
                    "Uploaded WAV audio contains zero audio frames.",
                    provider="speech",
                )
            return frames / float(rate)
    except InvalidAIRequestError:
        raise
    except Exception as exc:
        raise InvalidAIRequestError(
            "Uploaded WAV file header is corrupted or incomplete.",
            provider="speech",
        ) from exc


def validate_audio_upload(
    *,
    audio_bytes: bytes,
    claimed_content_type: str | None,
    max_audio_bytes: int,
    max_duration_seconds: float,
    claimed_duration_seconds: float | None = None,
) -> AudioValidationResult:
    """Validate audio payload bounds, content magic bytes, MIME compatibility, and duration."""
    if not audio_bytes:
        raise InvalidAIRequestError("Audio recording is empty.", provider="speech")

    if len(audio_bytes) > max_audio_bytes:
        raise InvalidAIRequestError(
            f"Audio upload exceeds maximum allowed size of {max_audio_bytes} bytes.",
            provider="speech",
        )

    sniffed_mime = detect_audio_mime_from_bytes(audio_bytes)
    if sniffed_mime is None:
        raise InvalidAIRequestError(
            "Unsupported or unrecognized audio binary content.",
            provider="speech",
        )

    if claimed_content_type:
        cleaned_claim = claimed_content_type.split(";")[0].strip().lower()
        if cleaned_claim and cleaned_claim != "application/octet-stream":
            if cleaned_claim not in ALLOWED_AUDIO_MIME_TYPES:
                raise InvalidAIRequestError(
                    f"Unsupported Content-Type '{cleaned_claim}' for audio upload.",
                    provider="speech",
                )
            claimed_family = MIME_CANONICAL_MAP[cleaned_claim][0]
            # Allow webm/ogg or mp3/mpeg compatibility, reject mismatches like wav bytes with mp4 header
            compatible_groups = {
                "audio/mpeg": {"audio/mpeg", "audio/mp3"},
                "audio/mp3": {"audio/mpeg", "audio/mp3"},
            }
            allowed_claims = compatible_groups.get(sniffed_mime, {sniffed_mime})
            if claimed_family not in allowed_claims:
                raise InvalidAIRequestError(
                    "Audio file content does not match declared audio MIME type.",
                    provider="speech",
                )

    measured_duration: float | None = claimed_duration_seconds
    if sniffed_mime == "audio/wav":
        measured_duration = _extract_wav_duration_seconds(audio_bytes)

    if measured_duration is not None:
        if measured_duration <= 0.0:
            raise InvalidAIRequestError(
                "Audio duration must be positive.",
                provider="speech",
            )
        if measured_duration > max_duration_seconds:
            raise InvalidAIRequestError(
                f"Audio duration ({measured_duration:.1f}s) exceeds maximum limit "
                f"of {max_duration_seconds:.1f}s.",
                provider="speech",
            )

    canonical_mime = MIME_CANONICAL_MAP[sniffed_mime][0]
    return AudioValidationResult(
        detected_mime_type=canonical_mime,
        size_bytes=len(audio_bytes),
        duration_seconds=measured_duration,
    )


@contextmanager
def temporary_audio_file(audio_bytes: bytes, *, mime_type: str) -> Iterator[Path]:
    """Write validated audio briefly inside a private temp file and always remove it afterwards."""
    suffix = MIME_CANONICAL_MAP.get(mime_type, ("audio/wav", ".bin"))[1]
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix="grs_voice_",
            suffix=suffix,
            delete=False,
        ) as handle:
            handle.write(audio_bytes)
            tmp_path = Path(handle.name)
        yield tmp_path
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
