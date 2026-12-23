"""Deterministic, explainable duplicate-grievance similarity scoring engine (Phase 4.5).

Uses only structured civic signals and normalized keyword overlap—no vector DB,
no external services, and no automatic status/merge mutations.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Literal
import unicodedata

# Signal weights strictly sum to 1.00.
WEIGHT_CATEGORY = 0.25
WEIGHT_DEPARTMENT = 0.20
WEIGHT_LOCATION = 0.20
WEIGHT_KEYWORDS = 0.25
WEIGHT_TIME_PROXIMITY = 0.10

_TOKEN_RE = re.compile(r"[a-z0-9\u0900-\u097f]{2,}", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_PII_DIGIT_RE = re.compile(r"^\d{6,}$")
_PII_PAN_RE = re.compile(r"^[a-z]{5}\d{4}[a-z]$", re.IGNORECASE)
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "can", "will", "should", "what", "when",
        "where", "which", "who", "how", "about", "into", "over", "under", "your",
        "our", "their", "been", "does", "did", "all", "any", "near", "very", "please",
    }
)

ConfidenceBand = Literal["HIGH", "MEDIUM", "LOW"]


@dataclass(frozen=True)
class GrievanceSignalSnapshot:
    """Minimal non-PII signals extracted from a grievance for deterministic comparison."""

    grievance_id: str
    category_id: str | None
    department_id: str | None
    broad_location_taluka: str | None
    broad_location_locality: str | None
    title: str | None
    complaint_text: str | None
    created_at: datetime


@dataclass(frozen=True)
class SignalBreakdown:
    """Per-signal deterministic scores contributing to the overall similarity."""

    category_score: float
    department_score: float
    location_score: float
    keyword_score: float
    time_proximity_score: float
    days_apart: float


@dataclass(frozen=True)
class DuplicateScoreResult:
    """Deterministic similarity assessment between a target and candidate grievance."""

    similarity_score: float
    confidence_band: ConfidenceBand
    matching_reasons: tuple[str, ...]
    breakdown: SignalBreakdown


def _normalize_label(value: str | None) -> str:
    if not value:
        return ""
    return _SPACE_RE.sub(" ", unicodedata.normalize("NFC", value)).strip().lower()


def extract_keywords(title: str | None, description: str | None) -> frozenset[str]:
    """Extract normalized, stopword-filtered keyword tokens (English + Devanagari)."""
    combined = f"{title or ''} {description or ''}"
    normalized = unicodedata.normalize("NFC", combined).lower()
    return frozenset(
        tok for tok in _TOKEN_RE.findall(normalized) if tok not in _STOPWORDS
    )


def _is_pii_like_token(token: str) -> bool:
    """Exclude obvious identifier/number tokens from explainable API matching_reasons."""
    if _PII_DIGIT_RE.match(token) or _PII_PAN_RE.match(token):
        return True
    if "@" in token:
        return True
    return False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_duplicate_similarity(
    target: GrievanceSignalSnapshot,
    candidate: GrievanceSignalSnapshot,
    *,
    time_window_days: int = 30,
    similarity_threshold: float = 0.45,
    high_confidence_threshold: float = 0.75,
) -> DuplicateScoreResult:
    """Compute deterministic similarity score and explainable reasons for two grievances."""
    reasons: list[str] = []

    # 1. Category match (0.25)
    t_cat = _normalize_label(target.category_id)
    c_cat = _normalize_label(candidate.category_id)
    if t_cat and c_cat and t_cat == c_cat:
        cat_score = 1.0
        reasons.append(f"same_category:{candidate.category_id}")
    else:
        cat_score = 0.0

    # 2. Department match (0.20)
    t_dept = _normalize_label(target.department_id)
    c_dept = _normalize_label(candidate.department_id)
    if t_dept and c_dept and t_dept == c_dept:
        dept_score = 1.0
        reasons.append(f"same_department:{candidate.department_id}")
    else:
        dept_score = 0.0

    # 3. Location / taluka & locality match (0.20)
    t_taluka = _normalize_label(target.broad_location_taluka)
    c_taluka = _normalize_label(candidate.broad_location_taluka)
    t_loc = _normalize_label(target.broad_location_locality)
    c_loc = _normalize_label(candidate.broad_location_locality)
    if t_taluka and c_taluka and t_taluka == c_taluka:
        if t_loc and c_loc and t_loc == c_loc:
            loc_score = 1.0
            reasons.append("same_taluka_and_locality")
        else:
            loc_score = 0.70
            reasons.append("same_taluka")
    else:
        loc_score = 0.0

    # 4. Normalized description keyword overlap via Jaccard similarity (0.25)
    t_kw = extract_keywords(target.title, target.complaint_text)
    c_kw = extract_keywords(candidate.title, candidate.complaint_text)
    shared = sorted(t_kw & c_kw)
    if t_kw and c_kw and shared:
        kw_score = len(shared) / len(t_kw | c_kw)
        safe_shared = [tok for tok in shared if not _is_pii_like_token(tok)]
        if safe_shared:
            preview = ",".join(safe_shared[:6])
            reasons.append(f"shared_keywords:{preview}")
        else:
            reasons.append("shared_keywords_redacted")
    else:
        kw_score = 0.0

    # 5. Time proximity within configurable window (0.10)
    t_dt = _ensure_utc(target.created_at)
    c_dt = _ensure_utc(candidate.created_at)
    days_apart = abs((t_dt - c_dt).total_seconds()) / 86400.0
    if time_window_days > 0 and days_apart <= time_window_days:
        time_score = max(0.0, 1.0 - (days_apart / float(time_window_days)))
        reasons.append(f"within_time_window_days:{days_apart:.1f}")
    else:
        time_score = 0.0

    weighted = (
        WEIGHT_CATEGORY * cat_score
        + WEIGHT_DEPARTMENT * dept_score
        + WEIGHT_LOCATION * loc_score
        + WEIGHT_KEYWORDS * kw_score
        + WEIGHT_TIME_PROXIMITY * time_score
    )
    final_score = round(min(1.0, max(0.0, weighted)), 4)

    if final_score >= high_confidence_threshold:
        band: ConfidenceBand = "HIGH"
    elif final_score >= similarity_threshold:
        band = "MEDIUM"
    else:
        band = "LOW"

    return DuplicateScoreResult(
        similarity_score=final_score,
        confidence_band=band,
        matching_reasons=tuple(reasons),
        breakdown=SignalBreakdown(
            category_score=round(cat_score, 4),
            department_score=round(dept_score, 4),
            location_score=round(loc_score, 4),
            keyword_score=round(kw_score, 4),
            time_proximity_score=round(time_score, 4),
            days_apart=round(days_apart, 2),
        ),
    )
