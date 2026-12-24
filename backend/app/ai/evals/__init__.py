"""Phase 4.14 AI Evaluation & Observability package."""

from app.ai.evals.dataset import DATASET_VERSION, SYNTHETIC_EVAL_CASES, validate_eval_dataset
from app.ai.evals.metrics import METRIC_DEFINITIONS, MetricKind, MetricStatus

__all__ = [
    "DATASET_VERSION",
    "METRIC_DEFINITIONS",
    "MetricKind",
    "MetricStatus",
    "SYNTHETIC_EVAL_CASES",
    "validate_eval_dataset",
]
