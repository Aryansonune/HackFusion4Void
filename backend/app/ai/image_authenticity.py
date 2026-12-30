"""Phase 4: Layered, explainable AI-generated vs real image authenticity detection.

Combines four bounded layers:
1. Metadata / EXIF forensics (original upload before Phase 3 stripping)
2. Pixel & frequency forensics (ELA + noise residual on sanitized image)
3. Gemini 2.5 Flash Vision assessment (via existing AIConfig / google-genai)
4. Weighted confidence fusion with strict false-positive and 1.0-cap guards
"""

from dataclasses import dataclass
from io import BytesIO
import logging
from typing import Literal, Protocol
import warnings

from google.genai import errors as genai_errors, types as genai_types
import httpx
import httpx2
from PIL import Image, ImageChops, ImageFilter, ImageStat, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.config import AIConfig, build_ai_config, require_approved_model
from app.ai.contracts import AIProviderName
from app.ai.errors import (
    AIConfigurationError,
    AIGatewayError,
    AIInvalidStructuredOutputError,
    AIProviderUnavailableError,
    AITimeoutError,
    sanitize_error_message,
)
from app.ai.providers.gemini import (
    ClientFactory,
    _default_client_factory,
    _map_api_error,
    build_gemini_response_schema,
)

logger = logging.getLogger(__name__)

AuthenticityClassification = Literal["REAL", "UNCERTAIN", "LIKELY_AI_GENERATED"]

_MAX_FORENSIC_DIM = 512
_MAX_VISION_DIM = 1024

_AI_SOFTWARE_SIGNATURES: tuple[str, ...] = (
    "midjourney",
    "dall-e",
    "dall\xc2\xb7e",
    "stable diffusion",
    "comfyui",
    "automatic1111",
    "imagen",
    "firefly",
    "trainedalgorithmicmedia",
    "c2pa",
    "ai_generated",
)

_EDIT_SOFTWARE_SIGNATURES: tuple[str, ...] = (
    "photoshop",
    "gimp",
    "lightroom",
    "canva",
    "snapseed",
    "picsart",
)


@dataclass(frozen=True)
class AuthenticitySignal:
    """Single explainable signal from one forensic layer."""

    layer: Literal["metadata", "pixel_frequency", "vision", "fusion"]
    score: float | None
    summary: str
    limitation: str


@dataclass(frozen=True)
class MetadataForensicsResult:
    score: float
    explicit_ai_marker: bool
    has_camera_exif: bool
    missing_exif: bool
    inconsistent_metadata: bool
    reason_codes: list[str]
    signals: list[AuthenticitySignal]


@dataclass(frozen=True)
class PixelForensicsResult:
    score: float
    ela_mean: float
    ela_stddev: float
    noise_stddev: float
    reason_codes: list[str]
    signals: list[AuthenticitySignal]


@dataclass(frozen=True)
class VisionForensicsResult:
    available: bool
    ai_score: float | None
    assessment: AuthenticityClassification | None
    model_confidence: float | None
    reason_codes: list[str]
    signals: list[AuthenticitySignal]


@dataclass(frozen=True)
class ImageAuthenticityResult:
    """Final Phase 4 layered authenticity assessment."""

    classification: AuthenticityClassification
    ai_confidence: float
    signals: list[AuthenticitySignal]
    human_review_required: bool
    reason_codes: list[str]


class VisionForensicsProvider(Protocol):
    """Protocol for pluggable vision assessment (Gemini 2.5 Flash or test double)."""

    def assess(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        description: str | None = None,
    ) -> VisionForensicsResult:
        """Return a bounded visual assessment without logging raw bytes."""
        ...


class _GeminiVisionOutputSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    assessment: Literal["REAL", "UNCERTAIN", "LIKELY_AI_GENERATED"]
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    visual_cues: list[str] = Field(default_factory=list, max_length=5)


def inspect_metadata_forensics(original_data: bytes) -> MetadataForensicsResult:
    """Layer 1: Inspect EXIF/text metadata on original bytes without logging sensitive values."""
    reason_codes: list[str] = []
    signals: list[AuthenticitySignal] = []
    explicit_ai_marker = False
    has_camera_exif = False
    missing_exif = True
    inconsistent_metadata = False

    head_lower = original_data[:65536].lower()
    head_matches = [
        sig for sig in _AI_SOFTWARE_SIGNATURES if sig.encode("utf-8") in head_lower
    ]
    if head_matches:
        explicit_ai_marker = True

    exif_values_lower: list[str] = []
    camera_make = ""
    camera_model = ""
    software_val = ""
    has_capture_tags = False

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(BytesIO(original_data), formats=["JPEG", "PNG", "WEBP"]) as img:
                exif = img.getexif()
                if exif and len(exif) > 0:
                    missing_exif = False
                    camera_make = str(exif.get(271) or "").strip()
                    camera_model = str(exif.get(272) or "").strip()
                    software_val = str(exif.get(305) or "").strip()
                    has_capture_tags = any(
                        exif.get(tag) is not None for tag in (36867, 33434, 33437, 34855)
                    )
                    for tag in (270, 271, 272, 305, 315):
                        val = exif.get(tag)
                        if val is not None:
                            exif_values_lower.append(str(val).lower())

                for key, val in (img.info or {}).items():
                    if isinstance(val, (str, bytes)) and key.lower() in {
                        "software",
                        "parameters",
                        "comment",
                        "description",
                        "xml:com.adobe.xmp",
                    }:
                        text = val.decode("utf-8", errors="ignore") if isinstance(val, bytes) else val
                        exif_values_lower.append(text[:1024].lower())
    except (UnidentifiedImageError, OSError, ValueError):
        pass

    joined_meta = " ".join(exif_values_lower)
    for sig in _AI_SOFTWARE_SIGNATURES:
        if sig in joined_meta:
            explicit_ai_marker = True

    if camera_make or camera_model or has_capture_tags:
        has_camera_exif = True

    if software_val and not (camera_make or camera_model):
        sw_lower = software_val.lower()
        if any(ed in sw_lower for ed in _EDIT_SOFTWARE_SIGNATURES):
            inconsistent_metadata = True

    if explicit_ai_marker:
        reason_codes.append("EXPLICIT_AI_METADATA_MARKER")
        score = 0.95
        signals.append(
            AuthenticitySignal(
                layer="metadata",
                score=score,
                summary="Explicit AI-generation or provenance software signature found in image metadata.",
                limitation="Metadata markers can be stripped or spoofed and should be corroborated.",
            )
        )
    elif has_camera_exif and not inconsistent_metadata:
        reason_codes.append("CAMERA_EXIF_PRESENT")
        score = 0.12
        signals.append(
            AuthenticitySignal(
                layer="metadata",
                score=score,
                summary="Camera capture EXIF tags (make/model or exposure settings) are present.",
                limitation="EXIF tags can be copied or forged; presence alone does not guarantee authenticity.",
            )
        )
    elif inconsistent_metadata:
        reason_codes.append("METADATA_INCONSISTENCY")
        score = 0.55
        signals.append(
            AuthenticitySignal(
                layer="metadata",
                score=score,
                summary="Editing software metadata present without matching camera capture tags.",
                limitation="Legitimate photo editors and messaging apps often strip camera tags.",
            )
        )
    else:
        reason_codes.append("MISSING_EXIF_METADATA")
        score = 0.50
        signals.append(
            AuthenticitySignal(
                layer="metadata",
                score=score,
                summary="EXIF camera metadata is absent.",
                limitation="Missing EXIF is common in messaging apps, screenshots, and social platforms; never proof of AI generation.",
            )
        )

    return MetadataForensicsResult(
        score=score,
        explicit_ai_marker=explicit_ai_marker,
        has_camera_exif=has_camera_exif,
        missing_exif=missing_exif,
        inconsistent_metadata=inconsistent_metadata,
        reason_codes=reason_codes,
        signals=signals,
    )


def inspect_pixel_forensics(sanitized_data: bytes) -> PixelForensicsResult:
    """Layer 2: Bounded ELA and noise-residual heuristics on sanitized pixel data."""
    reason_codes: list[str] = []
    signals: list[AuthenticitySignal] = []

    with Image.open(BytesIO(sanitized_data), formats=["JPEG", "PNG", "WEBP"]) as img:
        rgb = img.convert("RGB")
        rgb.thumbnail((_MAX_FORENSIC_DIM, _MAX_FORENSIC_DIM))

        # Error Level Analysis (re-encode at JPEG q=90 and measure residual)
        recomp_buf = BytesIO()
        rgb.save(recomp_buf, format="JPEG", quality=90)
        recomp_buf.seek(0)
        with Image.open(recomp_buf, formats=["JPEG"]) as recomp_img:
            ela_diff = ImageChops.difference(rgb, recomp_img.convert("RGB"))
            ela_stat = ImageStat.Stat(ela_diff)
            ela_mean = sum(ela_stat.mean) / 3.0
            ela_stddev = sum(ela_stat.stddev) / 3.0

        # High-frequency noise residual via difference from 1px box blur
        gray = rgb.convert("L")
        blurred = gray.filter(ImageFilter.BoxBlur(1))
        noise_diff = ImageChops.difference(gray, blurred)
        noise_stddev = ImageStat.Stat(noise_diff).stddev[0]

    # Heuristic scoring bounded to [0.15, 0.78] so pixel heuristics alone are never conclusive.
    score = 0.40
    if noise_stddev < 1.2:
        score += 0.18
        reason_codes.append("PIXEL_NOISE_SMOOTH")
    elif noise_stddev > 3.5:
        score -= 0.12
        reason_codes.append("PIXEL_NOISE_NATURAL")
    else:
        reason_codes.append("PIXEL_NOISE_MODERATE")

    if ela_stddev < 1.0 and ela_mean < 1.2:
        score += 0.12
        reason_codes.append("PIXEL_ELA_UNIFORM")
    elif ela_stddev > 5.5:
        score += 0.08
        reason_codes.append("PIXEL_ELA_ELEVATED_VARIANCE")
    else:
        reason_codes.append("PIXEL_ELA_NORMAL")

    score = max(0.15, min(0.78, round(score, 4)))
    signals.append(
        AuthenticitySignal(
            layer="pixel_frequency",
            score=score,
            summary=(
                f"ELA residual mean={ela_mean:.2f}, stddev={ela_stddev:.2f}; "
                f"high-frequency noise stddev={noise_stddev:.2f}."
            ),
            limitation=(
                "ELA and noise residuals are weak heuristics affected by prior JPEG compression, "
                "flat surfaces, and phone denoising; never conclusive alone."
            ),
        )
    )

    return PixelForensicsResult(
        score=score,
        ela_mean=round(ela_mean, 4),
        ela_stddev=round(ela_stddev, 4),
        noise_stddev=round(noise_stddev, 4),
        reason_codes=reason_codes,
        signals=signals,
    )


class GeminiVisionForensicsProvider:
    """Layer 3: Gemini multimodal vision forensic assessor using centralized AIConfig."""

    def __init__(
        self,
        *,
        ai_config: AIConfig | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._config = ai_config or build_ai_config()
        self._client_factory = client_factory or _default_client_factory

    def _prepare_vision_bytes(self, image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
        """Downsample large images before sending to Gemini to minimize payload size."""
        with Image.open(BytesIO(image_bytes), formats=["JPEG", "PNG", "WEBP"]) as img:
            if max(img.size) <= _MAX_VISION_DIM:
                return image_bytes, mime_type
            resized = img.copy()
            resized.thumbnail((_MAX_VISION_DIM, _MAX_VISION_DIM))
            out = BytesIO()
            fmt = "JPEG" if mime_type == "image/jpeg" else ("WEBP" if mime_type == "image/webp" else "PNG")
            if fmt == "JPEG" and resized.mode not in ("RGB", "L"):
                resized = resized.convert("RGB")
            resized.save(out, format=fmt)
            return out.getvalue(), mime_type

    def assess(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        description: str | None = None,
    ) -> VisionForensicsResult:
        if self._config.provider == AIProviderName.MOCK:
            return VisionForensicsResult(
                available=False,
                ai_score=None,
                assessment=None,
                model_confidence=None,
                reason_codes=["VISION_PROVIDER_MOCK_SKIPPED"],
                signals=[
                    AuthenticitySignal(
                        layer="vision",
                        score=None,
                        summary="Vision model skipped because AI provider is configured as mock.",
                        limitation="Assessment relies on metadata and pixel heuristics only.",
                    )
                ],
            )

        try:
            approved_model = require_approved_model(
                self._config.default_model,
                self._config,
                provider=AIProviderName.GEMINI.value,
            )
            api_key = (
                self._config.gemini_api_key.get_secret_value().strip()
                if self._config.gemini_api_key is not None
                else ""
            )
            if not api_key or api_key == "replace-with-gemini-api-key":
                raise AIConfigurationError(
                    "GEMINI_API_KEY is missing or placeholder.",
                    provider=AIProviderName.GEMINI.value,
                )

            payload_bytes, payload_mime = self._prepare_vision_bytes(image_bytes, mime_type)
            timeout_ms = max(100, int(round(self._config.request_timeout_seconds * 1000)))
            image_part = genai_types.Part.from_bytes(data=payload_bytes, mime_type=payload_mime)
            prompt = (
                "Assess whether this civic grievance image appears camera-captured (REAL), "
                "AI-generated (LIKELY_AI_GENERATED), or UNCERTAIN. Look for anatomical/perspective "
                "artifacts, synthetic textures, impossible text/signage, or natural camera realism. "
                "Return JSON only."
            )
            if description:
                prompt = f"{prompt} Context: {description[:200]}"

            client = self._client_factory(api_key=api_key, timeout_ms=timeout_ms)
            gen_config = genai_types.GenerateContentConfig(
                system_instruction=(
                    "You are a cautious image forensics assistant. Never claim certainty on ambiguous images; "
                    "use UNCERTAIN when evidence is weak."
                ),
                temperature=0.0,
                max_output_tokens=512,
                response_mime_type="application/json",
                response_schema=build_gemini_response_schema(_GeminiVisionOutputSchema),
                http_options=genai_types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=genai_types.HttpRetryOptions(attempts=1),
                ),
            )
            response = client.models.generate_content(
                model=approved_model,
                contents=[prompt, image_part],
                config=gen_config,
            )
            raw_text = getattr(response, "text", None) or ""
            parsed = _GeminiVisionOutputSchema.model_validate_json(raw_text)
        except (AITimeoutError, TimeoutError, httpx.TimeoutException, httpx2.TimeoutException) as exc:
            logger.warning("Phase 4 vision assessment timed out: %s", sanitize_error_message(str(exc)))
            return _unavailable_vision_result("VISION_TIMEOUT", "Vision model request timed out.")
        except (AIInvalidStructuredOutputError, ValidationError, ValueError) as exc:
            logger.warning("Phase 4 vision returned malformed output: %s", sanitize_error_message(str(exc)))
            return _unavailable_vision_result(
                "VISION_MALFORMED_RESPONSE",
                "Vision model returned malformed structured output.",
            )
        except genai_errors.APIError as exc:
            mapped = _map_api_error(exc)
            logger.warning("Phase 4 vision API error (%s)", mapped.code.value)
            return _unavailable_vision_result(
                "VISION_RATE_LIMITED" if mapped.code.value == "rate_limited" else "VISION_PROVIDER_ERROR",
                f"Vision provider unavailable ({mapped.code.value}).",
            )
        except (
            AIGatewayError,
            AIConfigurationError,
            AIProviderUnavailableError,
            ConnectionError,
            OSError,
            httpx.TransportError,
            httpx2.TransportError,
        ) as exc:
            logger.warning("Phase 4 vision unavailable: %s", sanitize_error_message(str(exc)))
            return _unavailable_vision_result("VISION_UNAVAILABLE", "Vision provider unavailable.")
        except Exception as exc:
            logger.warning("Phase 4 unexpected vision failure: %s", sanitize_error_message(str(exc)))
            return _unavailable_vision_result("VISION_INTERNAL_ERROR", "Vision provider failed safely.")

        if parsed.assessment == "LIKELY_AI_GENERATED":
            ai_score = parsed.confidence
        elif parsed.assessment == "REAL":
            ai_score = 1.0 - parsed.confidence
        else:
            ai_score = 0.50

        ai_score = max(0.0, min(1.0, round(ai_score, 4)))
        cue_summary = "; ".join(parsed.visual_cues[:3]) if parsed.visual_cues else "No specific cues listed."
        return VisionForensicsResult(
            available=True,
            ai_score=ai_score,
            assessment=parsed.assessment,
            model_confidence=round(parsed.confidence, 4),
            reason_codes=[f"VISION_{parsed.assessment}"],
            signals=[
                AuthenticitySignal(
                    layer="vision",
                    score=ai_score,
                    summary=f"Gemini Vision ({self._config.default_model}) assessment: {parsed.assessment} (conf={parsed.confidence:.2f}). {cue_summary}",
                    limitation="Vision LLMs are probabilistic and cannot be used as sole proof of AI generation.",
                )
            ],
        )


def _unavailable_vision_result(code: str, summary: str) -> VisionForensicsResult:
    return VisionForensicsResult(
        available=False,
        ai_score=None,
        assessment=None,
        model_confidence=None,
        reason_codes=[code],
        signals=[
            AuthenticitySignal(
                layer="vision",
                score=None,
                summary=summary,
                limitation="Provider failure never triggers an AI-generated classification on its own.",
            )
        ],
    )


def fuse_authenticity_signals(
    *,
    metadata: MetadataForensicsResult,
    pixel: PixelForensicsResult,
    vision: VisionForensicsResult,
) -> ImageAuthenticityResult:
    """Layer 4: Weighted fusion with strict false-positive and 1.0-confidence guards."""
    reason_codes = list(dict.fromkeys([*metadata.reason_codes, *pixel.reason_codes, *vision.reason_codes]))
    signals = [*metadata.signals, *pixel.signals, *vision.signals]

    if vision.available and vision.ai_score is not None:
        raw_score = (0.30 * metadata.score) + (0.25 * pixel.score) + (0.45 * vision.ai_score)
    else:
        raw_score = (0.55 * metadata.score) + (0.45 * pixel.score)

    ai_confidence = max(0.0, min(1.0, raw_score))

    # Detect conflicting signals (e.g. camera EXIF vs high vision AI score, or AI metadata vs low vision score)
    conflicting = False
    if vision.available and vision.ai_score is not None:
        if metadata.has_camera_exif and vision.ai_score >= 0.70:
            conflicting = True
        elif metadata.explicit_ai_marker and vision.ai_score <= 0.35:
            conflicting = True
    if conflicting:
        reason_codes.append("CONFLICTING_SIGNALS")

    # Critical Rule: Missing EXIF alone must produce UNCERTAIN (unless strong corroborated AI signals exist)
    strong_non_meta_ai = (
        (vision.available and vision.ai_score is not None and vision.ai_score >= 0.80 and pixel.score >= 0.60)
        or metadata.explicit_ai_marker
    )
    if metadata.missing_exif and not strong_non_meta_ai and ai_confidence > 0.55:
        ai_confidence = min(ai_confidence, 0.62)
        reason_codes.append("MISSING_EXIF_UNCERTAIN_GUARD")

    # Critical Rule: ai_confidence == 1.0 is ONLY allowed when explicit AI metadata/watermark
    # is combined with a high visual or pixel-forensic score.
    strong_visual_or_pixel = (
        pixel.score >= 0.65
        or (vision.available and vision.ai_score is not None and vision.ai_score >= 0.85)
    )
    if metadata.explicit_ai_marker and strong_visual_or_pixel:
        ai_confidence = 1.0
        reason_codes.append("CORROBORATED_EXPLICIT_AI_EVIDENCE")
    else:
        # Never assign 1.0 solely from Gemini or heuristics alone.
        cap = 0.85 if (vision.available and not metadata.explicit_ai_marker) else 0.95
        ai_confidence = min(ai_confidence, cap)

    ai_confidence = round(max(0.0, min(1.0, ai_confidence)), 4)

    if conflicting and ai_confidence < 0.85:
        classification: AuthenticityClassification = "UNCERTAIN"
        human_review_required = True
    elif ai_confidence >= 0.72:
        classification = "LIKELY_AI_GENERATED"
        human_review_required = True
    elif ai_confidence <= 0.32 and not metadata.missing_exif:
        classification = "REAL"
        human_review_required = False
    else:
        classification = "UNCERTAIN"
        human_review_required = True

    signals.append(
        AuthenticitySignal(
            layer="fusion",
            score=ai_confidence,
            summary=f"Weighted fusion -> {classification} (ai_confidence={ai_confidence:.2f}).",
            limitation="Automated authenticity detection is probabilistic and requires human review when uncertain or flagged.",
        )
    )

    return ImageAuthenticityResult(
        classification=classification,
        ai_confidence=ai_confidence,
        signals=signals,
        human_review_required=human_review_required,
        reason_codes=list(dict.fromkeys(reason_codes)),
    )


def detect_image_authenticity(
    *,
    original_data: bytes,
    sanitized_data: bytes,
    mime_type: str,
    description: str | None = None,
    vision_provider: VisionForensicsProvider | None = None,
) -> ImageAuthenticityResult:
    """Run all 4 layers of Phase 4 authenticity detection safely."""
    metadata_res = inspect_metadata_forensics(original_data)
    pixel_res = inspect_pixel_forensics(sanitized_data)
    provider = vision_provider or GeminiVisionForensicsProvider()
    vision_res = provider.assess(
        image_bytes=sanitized_data,
        mime_type=mime_type,
        description=description,
    )
    return fuse_authenticity_signals(
        metadata=metadata_res,
        pixel=pixel_res,
        vision=vision_res,
    )
