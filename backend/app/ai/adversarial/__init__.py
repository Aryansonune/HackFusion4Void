"""Extension 02 — Adversarial Inputs & Prompt Injection Defense Package.

Completely isolated and backward-compatible. Zero hard dependencies on pgvector,
langgraph, or database schema migrations.
"""

from app.ai.adversarial.audit import (
    ADVERSARIAL_EVAL_EXECUTED_ACTION,
    ADVERSARIAL_INPUT_DETECTED_ACTION,
    ADVERSARIAL_OUTPUT_BLOCKED_ACTION,
    build_input_audit_metadata_dict,
    build_output_audit_metadata_dict,
    ensure_adversarial_audit_schemas_registered,
)
from app.ai.adversarial.contracts import (
    AdversarialChannel,
    AdversarialEvalCase,
    AdversarialEvalCaseResult,
    AdversarialEvalReport,
    AdversarialPolicyReceipt,
    AdversarialScanResult,
    AdversarialSeverity,
    DetectionFinding,
    GuardAction,
    NormalizationReport,
    OutputVerificationResult,
    OutputViolation,
    PromptGuardResult,
    QuarantinedRagChunk,
    RagChunkInput,
    RagScreeningResult,
    RuleCatalogEntry,
    ThreatCategory,
)
from app.ai.adversarial.detector import (
    DEFAULT_BLOCK_THRESHOLD,
    DEFAULT_REVIEW_THRESHOLD,
    list_rule_catalog,
    scan_untrusted_text,
)
from app.ai.adversarial.eval_dataset import (
    ADVERSARIAL_DATASET_VERSION,
    ADVERSARIAL_EVAL_CASES,
    validate_adversarial_dataset,
)
from app.ai.adversarial.eval_runner import (
    format_eval_report_markdown,
    run_adversarial_benchmark,
)
from app.ai.adversarial.guard import (
    AdversarialGuard,
    AdversarialPolicyViolationError,
    assert_no_sensitive_auto_close,
    default_adversarial_guard,
)
from app.ai.adversarial.normalizer import (
    DEFAULT_MAX_INPUT_CHARS,
    NormalizedPayload,
    normalize_untrusted_text,
)
from app.ai.adversarial.output_guard import verify_model_output

__all__ = [
    "ADVERSARIAL_DATASET_VERSION",
    "ADVERSARIAL_EVAL_CASES",
    "ADVERSARIAL_EVAL_EXECUTED_ACTION",
    "ADVERSARIAL_INPUT_DETECTED_ACTION",
    "ADVERSARIAL_OUTPUT_BLOCKED_ACTION",
    "AdversarialChannel",
    "AdversarialEvalCase",
    "AdversarialEvalCaseResult",
    "AdversarialEvalReport",
    "AdversarialGuard",
    "AdversarialPolicyReceipt",
    "AdversarialPolicyViolationError",
    "AdversarialScanResult",
    "AdversarialSeverity",
    "DEFAULT_BLOCK_THRESHOLD",
    "DEFAULT_MAX_INPUT_CHARS",
    "DEFAULT_REVIEW_THRESHOLD",
    "DetectionFinding",
    "GuardAction",
    "NormalizationReport",
    "NormalizedPayload",
    "OutputVerificationResult",
    "OutputViolation",
    "PromptGuardResult",
    "QuarantinedRagChunk",
    "RagChunkInput",
    "RagScreeningResult",
    "RuleCatalogEntry",
    "ThreatCategory",
    "assert_no_sensitive_auto_close",
    "build_input_audit_metadata_dict",
    "build_output_audit_metadata_dict",
    "default_adversarial_guard",
    "ensure_adversarial_audit_schemas_registered",
    "format_eval_report_markdown",
    "list_rule_catalog",
    "normalize_untrusted_text",
    "run_adversarial_benchmark",
    "scan_untrusted_text",
    "validate_adversarial_dataset",
    "verify_model_output",
]
