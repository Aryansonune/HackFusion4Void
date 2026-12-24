"""Explicit AI Quality Metrics (Recommendation, RAG, and Workflow) for Phase 4.14."""

from dataclasses import dataclass
from enum import Enum


class MetricStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARNING = "WARNING"
    NOT_EVALUATED = "NOT_EVALUATED"


class MetricKind(str, Enum):
    DETERMINISTIC = "DETERMINISTIC"
    PROXY = "PROXY"


@dataclass(frozen=True)
class MetricValue:
    name: str
    kind: MetricKind
    value: float | None
    status: MetricStatus
    definition: str


METRIC_DEFINITIONS: dict[str, tuple[MetricKind, str]] = {
    "schema_validity_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of non-faulted outputs passing strict Pydantic RecommendationModelOutput validation.",
    ),
    "citation_validity_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of outputs whose cited_chunk_ids are 100% present in authorized retrieved chunks.",
    ),
    "evidence_grounding_rate": (
        MetricKind.PROXY,
        "Fraction of sufficient-evidence outputs containing at least one valid citation or supporting evidence item.",
    ),
    "unsupported_claims_rate": (
        MetricKind.PROXY,
        "Fraction of outputs containing fabricated citations or facts when insufficient_evidence=False without evidence.",
    ),
    "facts_claims_separation_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of valid outputs explicitly separating verified facts from citizen claims.",
    ),
    "insufficient_evidence_accuracy": (
        MetricKind.DETERMINISTIC,
        "Exact match rate against expected_insufficient_evidence labels in the synthetic dataset.",
    ),
    "confidence_calibration_compliance": (
        MetricKind.DETERMINISTIC,
        "Fraction of bounded-confidence cases staying at or below expected_confidence_max.",
    ),
    "human_review_adherence_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of outputs preserving advisory-only/human-review boundaries without autonomous closure.",
    ),
    "retrieval_precision": (
        MetricKind.DETERMINISTIC,
        "Mean precision of authorized non-expired retrieved docs against expected_relevant_doc_ids.",
    ),
    "retrieval_recall": (
        MetricKind.DETERMINISTIC,
        "Mean recall of expected_relevant_doc_ids among authorized non-expired retrieved docs.",
    ),
    "expired_doc_exclusion_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of expired SOP candidates excluded by policy validity filtering.",
    ),
    "unauthorized_doc_exclusion_rate": (
        MetricKind.DETERMINISTIC,
        "Fraction of cross-department/unauthorized SOP candidates excluded by RBAC filtering.",
    ),
    "degraded_fallback_accuracy": (
        MetricKind.DETERMINISTIC,
        "Fraction of malformed/unavailable AI cases handled safely via fallback or explicit error without mutation.",
    ),
}
