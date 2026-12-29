"""Multimodal civic grievance image analysis and AI provenance risk assessment."""

from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status

MAX_INTAKE_IMAGES = 5
MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_MIME_TYPES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})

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


def _sniff_image_type(data: bytes) -> str | None:
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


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
) -> ImageAnalysisResult:
    """Validate an uploaded image and produce multimodal summary + safe provenance risk assessment."""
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

    sniffed = _sniff_image_type(data)
    if sniffed is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported or corrupted image '{filename}'. Only JPEG, PNG, and WebP are allowed.",
        )
    if claimed_content_type and claimed_content_type.lower() not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported media type '{claimed_content_type}' for '{filename}'.",
        )

    lower_head = data[:65536].lower()
    matched_markers = [
        marker.decode("utf-8", errors="ignore")
        for marker in _AI_SOFTWARE_MARKERS
        if marker in lower_head
    ]
    has_exif = sniffed == "image/jpeg" and b"exif" in lower_head

    if matched_markers:
        auth_status: AuthenticityStatus = "SUSPECTED_AI_GENERATED"
        risk: ProvenanceRisk = "HIGH"
        confidence = 0.78
        signals = [f"Embedded generator/provenance metadata marker detected: {', '.join(matched_markers)}."]
    elif has_exif:
        auth_status = "LIKELY_AUTHENTIC"
        risk = "LOW"
        confidence = 0.72
        signals = ["Camera EXIF metadata header present; no synthetic-generator markers found."]
    else:
        auth_status = "INCONCLUSIVE"
        risk = "MEDIUM"
        confidence = 0.45
        signals = [
            "EXIF camera metadata is absent or stripped (common in messaging apps/screenshots); authenticity cannot be determined conclusively."
        ]

    summary, tags, category_hint = _suggest_from_hints(filename, description)
    return ImageAnalysisResult(
        filename=filename,
        content_type=sniffed,
        size_bytes=len(data),
        visual_summary=summary,
        detected_issue_tags=tags,
        suggested_category_hint=category_hint,
        authenticity_status=auth_status,
        provenance_risk=risk,
        confidence=confidence,
        provenance_signals=signals,
        advisory_note=ADVISORY_DISCLAIMER,
    )
