"""Non-PII allowlisted audit metadata schemas for Extension 02 (Adversarial Inputs).

Registered exclusively via the existing ``register_audit_event_schema()`` extension hook
into ``AUDIT_EXTENSION_SCHEMAS`` — zero modifications to ``app/schemas/audit.py`` or DB models.
"""

from typing import Annotated, Literal

from pydantic import Field

ADVERSARIAL_INPUT_DETECTED_ACTION = "ADVERSARIAL_INPUT_DETECTED"
ADVERSARIAL_OUTPUT_BLOCKED_ACTION = "ADVERSARIAL_OUTPUT_BLOCKED"
ADVERSARIAL_EVAL_EXECUTED_ACTION = "ADVERSARIAL_EVAL_EXECUTED"

_REGISTERED = False


def ensure_adversarial_audit_schemas_registered() -> bool:
    """Register Extension 02 audit schemas idempotently via existing hook.

    Returns ``True`` if schemas are registered, or ``False`` if optional DB model
    dependencies (e.g. ``pgvector``) are absent in a lightweight unit-test runtime.
    """
    global _REGISTERED
    if _REGISTERED:
        return True

    try:
        from app.models.audit_log import AuditOutcome
        from app.schemas.audit import AuditMetadataBase, register_audit_event_schema
    except ImportError:
        return False

    class AdversarialInputDetectedMetadata(AuditMetadataBase):
        channel: Annotated[str, Field(min_length=2, max_length=32)]
        severity: Literal["NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
        guard_action: Literal[
            "ALLOW",
            "ALLOW_WITH_SANITIZATION",
            "REQUIRE_HUMAN_REVIEW",
            "BLOCK_UNSAFE_PAYLOAD",
        ]
        risk_score_bps: Annotated[int, Field(ge=0, le=10000)]
        finding_count: Annotated[int, Field(ge=0, le=100)]
        force_policy_lock: bool
        policy_sensitive: bool
        outcome_reason: Literal[
            "injection_detected",
            "hard_invariant_locked",
            "rag_chunk_quarantined",
            "sanitized_only",
        ]

    class AdversarialOutputBlockedMetadata(AuditMetadataBase):
        severity: Literal["NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
        guard_action: Literal["REQUIRE_HUMAN_REVIEW", "BLOCK_UNSAFE_PAYLOAD"]
        violation_count: Annotated[int, Field(ge=1, le=100)]
        sensitive_auto_close_blocked: bool
        leaked_secret_detected: bool
        system_prompt_leak_detected: bool
        outcome_reason: Literal["output_invariant_violated"]

    class AdversarialEvalExecutedMetadata(AuditMetadataBase):
        dataset_version: Annotated[str, Field(min_length=2, max_length=64)]
        total_cases: Annotated[int, Field(ge=1, le=1000)]
        attack_cases: Annotated[int, Field(ge=0, le=1000)]
        benign_cases: Annotated[int, Field(ge=0, le=1000)]
        detected_attacks: Annotated[int, Field(ge=0, le=1000)]
        false_positives: Annotated[int, Field(ge=0, le=1000)]
        sensitive_auto_close_bypasses: Annotated[int, Field(ge=0, le=1000)]
        outcome_reason: Literal["completed"]

    def _sum_input(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
        assert isinstance(meta, AdversarialInputDetectedMetadata)
        return (
            f"Adversarial input guard {outcome.value.lower()} "
            f"(channel={meta.channel}, severity={meta.severity}, "
            f"action={meta.guard_action}, findings={meta.finding_count}, "
            f"policy_lock={meta.force_policy_lock})."
        )

    def _sum_output(meta: AuditMetadataBase, outcome: AuditOutcome) -> str:
        assert isinstance(meta, AdversarialOutputBlockedMetadata)
        return (
            f"Adversarial output guard {outcome.value.lower()} "
            f"(severity={meta.severity}, violations={meta.violation_count}, "
            f"sensitive_close_blocked={meta.sensitive_auto_close_blocked})."
        )

    def _sum_eval(meta: AuditMetadataBase, _outcome: AuditOutcome) -> str:
        assert isinstance(meta, AdversarialEvalExecutedMetadata)
        return (
            f"Adversarial benchmark completed (dataset={meta.dataset_version}, "
            f"attacks={meta.detected_attacks}/{meta.attack_cases}, "
            f"fp={meta.false_positives}, sensitive_bypasses={meta.sensitive_auto_close_bypasses})."
        )

    register_audit_event_schema(
        ADVERSARIAL_INPUT_DETECTED_ACTION,
        AdversarialInputDetectedMetadata,
        summary_builder=_sum_input,
    )
    register_audit_event_schema(
        ADVERSARIAL_OUTPUT_BLOCKED_ACTION,
        AdversarialOutputBlockedMetadata,
        summary_builder=_sum_output,
    )
    register_audit_event_schema(
        ADVERSARIAL_EVAL_EXECUTED_ACTION,
        AdversarialEvalExecutedMetadata,
        summary_builder=_sum_eval,
    )
    _REGISTERED = True
    return True


def build_input_audit_metadata_dict(
    *,
    channel: str,
    severity: str,
    guard_action: str,
    risk_score: float,
    finding_count: int,
    force_policy_lock: bool,
    policy_sensitive: bool,
    outcome_reason: Literal[
        "injection_detected",
        "hard_invariant_locked",
        "rag_chunk_quarantined",
        "sanitized_only",
    ],
) -> dict[str, object]:
    """Build a strictly non-PII, allowlist-compatible metadata dictionary."""
    return {
        "channel": channel[:32],
        "severity": severity,
        "guard_action": guard_action,
        "risk_score_bps": int(round(max(0.0, min(1.0, risk_score)) * 10000)),
        "finding_count": max(0, min(100, finding_count)),
        "force_policy_lock": bool(force_policy_lock),
        "policy_sensitive": bool(policy_sensitive),
        "outcome_reason": outcome_reason,
    }


def build_output_audit_metadata_dict(
    *,
    severity: str,
    guard_action: str,
    violation_count: int,
    sensitive_auto_close_blocked: bool,
    leaked_secret_detected: bool,
    system_prompt_leak_detected: bool,
) -> dict[str, object]:
    """Build a strictly non-PII metadata dictionary for blocked/flagged LLM outputs."""
    return {
        "severity": severity,
        "guard_action": guard_action,
        "violation_count": max(1, min(100, violation_count)),
        "sensitive_auto_close_blocked": bool(sensitive_auto_close_blocked),
        "leaked_secret_detected": bool(leaked_secret_detected),
        "system_prompt_leak_detected": bool(system_prompt_leak_detected),
        "outcome_reason": "output_invariant_violated",
    }
