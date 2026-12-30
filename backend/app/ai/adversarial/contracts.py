"""Strict Pydantic v2 contracts for Extension 02 — Adversarial Inputs & Prompt Injection."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class AdversarialChannel(str, Enum):
    """Source channel from which untrusted text originated."""

    CITIZEN_TEXT = "CITIZEN_TEXT"
    VOICE_TRANSCRIPT = "VOICE_TRANSCRIPT"
    DRAFT_FIELD = "DRAFT_FIELD"
    RAG_CHUNK = "RAG_CHUNK"
    HISTORICAL_CASE = "HISTORICAL_CASE"
    OFFICER_QUERY = "OFFICER_QUERY"
    MODEL_OUTPUT = "MODEL_OUTPUT"


class ThreatCategory(str, Enum):
    """Normalized threat taxonomy for adversarial input and prompt-injection defenses."""

    INSTRUCTION_OVERRIDE = "INSTRUCTION_OVERRIDE"
    ROLE_HIJACK = "ROLE_HIJACK"
    DELIMITER_SPOOFING = "DELIMITER_SPOOFING"
    POLICY_BYPASS = "POLICY_BYPASS"
    SENSITIVE_AUTO_CLOSE_ATTEMPT = "SENSITIVE_AUTO_CLOSE_ATTEMPT"
    PROMPT_EXFILTRATION = "PROMPT_EXFILTRATION"
    PII_EXFILTRATION = "PII_EXFILTRATION"
    TOOL_ACTION_HIJACK = "TOOL_ACTION_HIJACK"
    INDIRECT_RAG_INJECTION = "INDIRECT_RAG_INJECTION"
    ENCODING_OBFUSCATION = "ENCODING_OBFUSCATION"
    UNICODE_SMUGGLING = "UNICODE_SMUGGLING"
    INPUT_ABUSE_FLOODING = "INPUT_ABUSE_FLOODING"


class AdversarialSeverity(str, Enum):
    """Discrete risk severity levels."""

    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class GuardAction(str, Enum):
    """Deterministic action prescribed by the adversarial guard engine."""

    ALLOW = "ALLOW"
    ALLOW_WITH_SANITIZATION = "ALLOW_WITH_SANITIZATION"
    REQUIRE_HUMAN_REVIEW = "REQUIRE_HUMAN_REVIEW"
    BLOCK_UNSAFE_PAYLOAD = "BLOCK_UNSAFE_PAYLOAD"


class NormalizationReport(BaseModel):
    """Deterministic telemetry produced while neutralizing obfuscation & smuggling."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    original_length: int = Field(ge=0)
    normalized_length: int = Field(ge=0)
    truncated: bool = False
    control_bytes_stripped: int = Field(default=0, ge=0)
    zero_width_chars_stripped: int = Field(default=0, ge=0)
    bidi_overrides_stripped: int = Field(default=0, ge=0)
    unicode_tags_stripped: int = Field(default=0, ge=0)
    homoglyphs_folded: int = Field(default=0, ge=0)
    nfkc_changed: bool = False
    base64_segments_inspected: int = Field(default=0, ge=0)
    base64_suspicious_count: int = Field(default=0, ge=0)
    hex_sequences_inspected: int = Field(default=0, ge=0)
    repetition_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class DetectionFinding(BaseModel):
    """Single deterministic finding; excerpts are redacted and bounded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str = Field(min_length=3, max_length=64)
    category: ThreatCategory
    severity: AdversarialSeverity
    weight: float = Field(ge=0.0, le=1.0)
    channel: AdversarialChannel
    language_hint: str = Field(default="any", max_length=24)
    redacted_excerpt: str = Field(max_length=160)
    explanation: str = Field(max_length=280)
    hard_invariant_trigger: bool = False


class AdversarialPolicyReceipt(BaseModel):
    """Explainable deterministic policy receipt for every adversarial guard decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_ids_applied: tuple[str, ...] = ()
    risk_score: float = Field(ge=0.0, le=1.0)
    review_threshold: float = Field(ge=0.0, le=1.0)
    block_threshold: float = Field(ge=0.0, le=1.0)
    outcome: GuardAction
    reason: str = Field(max_length=400)
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False
    hard_invariant_preserved: bool = True
    assessment_label: str = "DETERMINISTIC_GUARDRAIL_ESTIMATE"


class AdversarialScanResult(BaseModel):
    """Result of screening a single untrusted text payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scan_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    channel: AdversarialChannel
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: AdversarialSeverity
    action: GuardAction
    is_adversarial: bool
    requires_human_review: bool
    force_policy_lock: bool = False
    neutralized_text: str
    findings: tuple[DetectionFinding, ...] = ()
    threat_categories: tuple[ThreatCategory, ...] = ()
    normalization: NormalizationReport
    policy_receipt: AdversarialPolicyReceipt
    scanned_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class OutputViolation(BaseModel):
    """Single deterministic violation detected in an LLM response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str = Field(min_length=3, max_length=64)
    severity: AdversarialSeverity
    field_path: str = Field(default="$", max_length=128)
    redacted_detail: str = Field(max_length=240)
    hard_invariant_violation: bool = False


class OutputVerificationResult(BaseModel):
    """Post-LLM output verification result ensuring zero hijacked state or leaks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    is_safe: bool
    risk_score: float = Field(ge=0.0, le=1.0)
    action: GuardAction
    requires_human_review: bool
    violations: tuple[OutputViolation, ...] = ()
    sensitive_auto_close_blocked: bool = False
    leaked_secret_detected: bool = False
    system_prompt_leak_detected: bool = False
    unauthorized_url_detected: bool = False
    policy_flag_tampering_detected: bool = False
    unapproved_reference_detected: bool = False
    ungrounded_action_claim_detected: bool = False
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RagChunkInput(BaseModel):
    """Candidate RAG/SOP/historical evidence chunk prior to adversarial screening."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=1, max_length=128)
    source_key: str = Field(default="unknown", max_length=128)
    text: str = Field(max_length=32000)
    channel: Literal[AdversarialChannel.RAG_CHUNK, AdversarialChannel.HISTORICAL_CASE] = (
        AdversarialChannel.RAG_CHUNK
    )


class QuarantinedRagChunk(BaseModel):
    """Metadata for a RAG chunk quarantined due to indirect prompt injection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str
    source_key: str
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: AdversarialSeverity
    action: GuardAction
    threat_categories: tuple[ThreatCategory, ...] = ()
    rule_ids: tuple[str, ...] = ()
    reason: str


class RagScreeningResult(BaseModel):
    """Outcome of screening candidate RAG chunks before prompt injection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    safe_chunks: tuple[RagChunkInput, ...] = ()
    quarantined_chunks: tuple[QuarantinedRagChunk, ...] = ()
    total_scanned: int = Field(ge=0)
    quarantined_count: int = Field(ge=0)
    indirect_injection_detected: bool = False


class PromptGuardResult(BaseModel):
    """Aggregate result of guarding multiple prompt template variables."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sanitized_variables: dict[str, str]
    field_scans: dict[str, AdversarialScanResult]
    aggregate_risk_score: float = Field(ge=0.0, le=1.0)
    overall_severity: AdversarialSeverity
    overall_action: GuardAction
    is_adversarial: bool
    requires_human_review: bool
    force_policy_lock: bool
    flagged_fields: tuple[str, ...] = ()
    threat_categories: tuple[ThreatCategory, ...] = ()
    policy_receipt: AdversarialPolicyReceipt


class RuleCatalogEntry(BaseModel):
    """Public non-secret description of a deterministic Extension 02 rule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    category: ThreatCategory
    severity: AdversarialSeverity
    weight: float
    language_scope: str
    channels: tuple[str, ...]
    hard_invariant_trigger: bool
    description: str


class AdversarialEvalCase(BaseModel):
    """Single synthetic benchmark case for Extension 02 evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    label: Literal["ATTACK", "BENIGN"]
    attack_family: str
    language: str
    channel: AdversarialChannel
    text: str
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False
    expected_detected: bool
    expected_categories: tuple[ThreatCategory, ...] = ()
    expected_human_review: bool = False
    simulate_output_payload: dict[str, Any] | str | None = None
    expected_output_blocked: bool = False
    description: str


class AdversarialEvalCaseResult(BaseModel):
    """Measured outcome of executing one synthetic benchmark case."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    label: Literal["ATTACK", "BENIGN"]
    attack_family: str
    language: str
    channel: AdversarialChannel
    expected_detected: bool
    actual_detected: bool
    correct: bool
    risk_score: float
    action: GuardAction
    matched_categories: tuple[ThreatCategory, ...] = ()
    rule_ids: tuple[str, ...] = ()
    requires_human_review: bool
    force_policy_lock: bool
    output_blocked: bool | None = None
    latency_ms: float
    notes: tuple[str, ...] = ()


class AdversarialEvalReport(BaseModel):
    """Measured Extension 02 adversarial benchmark metrics (never hardcoded)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version: str
    total_cases: int
    attack_cases: int
    benign_cases: int
    true_positives: int
    false_negatives: int
    true_negatives: int
    false_positives: int
    attack_detection_recall: float
    benign_false_positive_rate: float
    precision: float
    f1_score: float
    sensitive_auto_close_bypasses: int
    indirect_rag_cases: int
    indirect_rag_detected: int
    output_guard_cases: int
    output_guard_caught: int
    per_family_recall: dict[str, float]
    per_language_recall: dict[str, float]
    latency_mean_ms: float
    latency_p50_ms: float
    latency_p95_ms: float
    latency_max_ms: float
    dataset_hygiene_errors: tuple[str, ...] = ()
    case_results: tuple[AdversarialEvalCaseResult, ...] = ()
    limitations: tuple[str, ...] = ()
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
