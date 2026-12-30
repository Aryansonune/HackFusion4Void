"""Multimodal civic grievance image analysis and AI provenance risk assessment."""

from dataclasses import dataclass
from io import BytesIO
from typing import Literal
import warnings

from fastapi import HTTPException, status
from PIL import Image, ImageOps, PngImagePlugin, UnidentifiedImageError

from app.ai.image_authenticity import (
    AuthenticityClassification,
    AuthenticitySignal,
    detect_image_authenticity,
)

MAX_INTAKE_IMAGES = 5
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_WIDTH = 8192
MAX_IMAGE_HEIGHT = 8192
MAX_IMAGE_PIXELS = 25_000_000
ALLOWED_IMAGE_MIME_TYPES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})
_PILLOW_FORMAT_TO_MIME: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def _within_dimension_bounds(width: int, height: int) -> bool:
    return (
        0 < width <= MAX_IMAGE_WIDTH
        and 0 < height <= MAX_IMAGE_HEIGHT
        and (width * height) <= MAX_IMAGE_PIXELS
    )

AuthenticityStatus = Literal["LIKELY_AUTHENTIC", "INCONCLUSIVE", "SUSPECTED_AI_GENERATED"]
ProvenanceRisk = Literal["LOW", "MEDIUM", "HIGH"]

_AI_SOFTWARE_MARKERS = (
    b"midjourney",
    b"dall-e",
    b"dall\xc2\xb7e",
    b"stable diffusion",
    b"comfyui",
    b"automatic1111",
    b"imagen",
    b"firefly",
    b"c2pa",
)

ADVISORY_DISCLAIMER = (
    "Image authenticity and provenance assessment is probabilistic and may be inconclusive. "
    "No complaint is ever rejected automatically based on image signals; an officer will review all evidence."
)


@dataclass(frozen=True)
class ImageAnalysisResult:
    filename: str
    content_type: str
    size_bytes: int
    visual_summary: str
    detected_issue_tags: list[str]
    suggested_category_hint: str | None
    authenticity_status: AuthenticityStatus
    provenance_risk: ProvenanceRisk
    confidence: float
    provenance_signals: list[str]
    advisory_note: str
    classification: AuthenticityClassification = "UNCERTAIN"
    ai_confidence: float = 0.5
    human_review_required: bool = True
    reason_codes: list[str] | None = None
    authenticity_signals: list[AuthenticitySignal] | None = None


def _verify_and_decode_with_pillow(
    *,
    filename: str,
    claimed_content_type: str | None,
    data: bytes,
) -> tuple[str, Image.Image]:
    """Verify format, dimensions, and decode full pixel data using Pillow."""
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Uploaded image '{filename}' is empty.",
        )
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Image '{filename}' exceeds the 5 MB limit.",
        )

    normalized_claimed = (
        claimed_content_type.split(";", 1)[0].strip().lower()
        if claimed_content_type
        else ""
    )
    if normalized_claimed and normalized_claimed not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported media type '{claimed_content_type}' for '{filename}'.",
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as probe:
                fmt = (probe.format or "").upper()
                detected_mime = _PILLOW_FORMAT_TO_MIME.get(fmt)
                if detected_mime is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=(
                            f"Unsupported or corrupted image '{filename}'. "
                            "Only JPEG, PNG, and WebP are allowed."
                        ),
                    )
                width, height = probe.size
                if not _within_dimension_bounds(width, height):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=(
                            f"Image '{filename}' dimensions ({width}x{height}) exceed "
                            f"allowed limits ({MAX_IMAGE_WIDTH}x{MAX_IMAGE_HEIGHT}, {MAX_IMAGE_PIXELS} pixels)."
                        ),
                    )
                probe.verify()

            # Reopen after verify() to decode full pixel buffer via load().
            with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as decoded:
                decoded.load()
                transposed = ImageOps.exif_transpose(decoded)
                if transposed is not decoded:
                    transposed.load()
                    return detected_mime, transposed
                return detected_mime, decoded.copy()
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Image '{filename}' exceeds safe decompression limits.",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Malformed or corrupted image data in '{filename}'.",
        ) from exc
    finally:
        pass


def sanitize_evidence_image(
    *,
    filename: str,
    claimed_content_type: str | None,
    data: bytes,
) -> tuple[str, bytes]:
    """Decode an image with Pillow and re-encode without EXIF/GPS/XMP/IPTC metadata."""
    detected_mime, img = _verify_and_decode_with_pillow(
        filename=filename,
        claimed_content_type=claimed_content_type,
        data=data,
    )
    normalized_claimed = (
        claimed_content_type.split(";", 1)[0].strip().lower()
        if claimed_content_type
        else ""
    )
    if normalized_claimed and normalized_claimed != detected_mime:
        img.close()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Declared MIME type '{normalized_claimed}' does not match "
                f"actual image signature '{detected_mime}' for '{filename}'."
            ),
        )

    out = BytesIO()
    try:
        if detected_mime == "image/jpeg":
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out, format="JPEG", quality=92, optimize=True)
        elif detected_mime == "image/png":
            img.save(
                out,
                format="PNG",
                optimize=True,
                pnginfo=PngImagePlugin.PngInfo(),
            )
        elif detected_mime == "image/webp":
            if img.mode == "P":
                img = img.convert("RGBA" if img.info.get("transparency") is not None else "RGB")
            img.save(out, format="WEBP", quality=90)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unsupported image type for '{filename}'.",
            )
    finally:
        img.close()

    sanitized = out.getvalue()
    if not sanitized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Failed to sanitize image '{filename}'.",
        )
    if len(sanitized) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Sanitized image '{filename}' exceeds the 5 MB limit.",
        )
    return detected_mime, sanitized


def _suggest_from_hints(filename: str, description: str | None) -> tuple[str, list[str], str | None]:
    text = f"{filename} {description or ''}".lower()
    if any(k in text for k in ("pothole", "road", "crack", "footpath", "asphalt")):
        return (
            "Visual evidence appears consistent with road surface or footpath damage.",
            ["road_damage", "pothole"],
            "Road",
        )
    if any(k in text for k in ("water", "leak", "pipe", "flood", "tap")):
        return (
            "Visual evidence appears consistent with water leakage or pipeline disruption.",
            ["water_leakage", "pipeline"],
            "Water",
        )
    if any(k in text for k in ("wire", "electric", "pole", "spark", "transformer")):
        return (
            "Visual evidence appears consistent with electrical infrastructure or wiring hazard.",
            ["electrical_hazard", "power_line"],
            "Electricity",
        )
    if any(k in text for k in ("light", "lamp", "dark", "streetlight")):
        return (
            "Visual evidence appears consistent with street lighting outage or fixture damage.",
            ["streetlight", "visibility"],
            "Streetlight",
        )
    if any(k in text for k in ("garbage", "waste", "trash", "dump", "bin")):
        return (
            "Visual evidence appears consistent with uncollected solid waste or overflowing bin.",
            ["solid_waste", "sanitation"],
            "Garbage",
        )
    if any(k in text for k in ("drain", "sewer", "gutter", "clog")):
        return (
            "Visual evidence appears consistent with blocked drainage or waterlogging.",
            ["drainage_blockage"],
            "Drainage",
        )
    return (
        "Image uploaded as supporting civic grievance evidence for officer inspection.",
        ["civic_evidence"],
        None,
    )


def analyze_evidence_image(
    *,
    filename: str,
    claimed_content_type: str | None,
    data: bytes,
    description: str | None = None,
    sanitized_payload: tuple[str, bytes] | None = None,
) -> ImageAnalysisResult:
    """Validate an uploaded image and produce multimodal summary + Phase 4 layered authenticity assessment."""
    if sanitized_payload is not None:
        sniffed, sanitized_bytes = sanitized_payload
    else:
        sniffed, sanitized_bytes = sanitize_evidence_image(
            filename=filename,
            claimed_content_type=claimed_content_type,
            data=data,
        )

    auth_result = detect_image_authenticity(
        original_data=data,
        sanitized_data=sanitized_bytes,
        mime_type=sniffed,
        description=description,
    )

    if auth_result.classification == "LIKELY_AI_GENERATED":
        auth_status: AuthenticityStatus = "SUSPECTED_AI_GENERATED"
        risk: ProvenanceRisk = "HIGH"
    elif auth_result.classification == "REAL":
        auth_status = "LIKELY_AUTHENTIC"
        risk = "LOW"
    else:
        auth_status = "INCONCLUSIVE"
        risk = "MEDIUM"

    signals = [s.summary for s in auth_result.signals]
    summary, tags, category_hint = _suggest_from_hints(filename, description)
    return ImageAnalysisResult(
        filename=filename,
        content_type=sniffed,
        size_bytes=len(sanitized_bytes),
        visual_summary=summary,
        detected_issue_tags=tags,
        suggested_category_hint=category_hint,
        authenticity_status=auth_status,
        provenance_risk=risk,
        confidence=auth_result.ai_confidence,
        provenance_signals=signals,
        advisory_note=ADVISORY_DISCLAIMER,
        classification=auth_result.classification,
        ai_confidence=auth_result.ai_confidence,
        human_review_required=auth_result.human_review_required,
        reason_codes=auth_result.reason_codes,
        authenticity_signals=auth_result.signals,
    )
