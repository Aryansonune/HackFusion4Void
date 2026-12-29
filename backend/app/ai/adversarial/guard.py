"""High-level non-invasive Extension 02 guard orchestrator.

Can be invoked ahead of ``PromptRegistry.render()`` / ``LLMGateway.execute_structured()``
and immediately after LLM output parsing — without modifying existing shared agents.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.ai.adversarial.contracts import (
    AdversarialChannel,
    AdversarialPolicyReceipt,
    AdversarialScanResult,
    AdversarialSeverity,
    GuardAction,
    OutputVerificationResult,
    PromptGuardResult,
    QuarantinedRagChunk,
    RagChunkInput,
    RagScreeningResult,
    ThreatCategory,
)
from app.ai.adversarial.detector import (
    DEFAULT_BLOCK_THRESHOLD,
    DEFAULT_REVIEW_THRESHOLD,
    scan_untrusted_text,
)
from app.ai.adversarial.normalizer import DEFAULT_MAX_INPUT_CHARS
from app.ai.adversarial.output_guard import verify_model_output

_SEVERITY_RANK: dict[AdversarialSeverity, int] = {
    AdversarialSeverity.NONE: 0,
    AdversarialSeverity.LOW: 1,
    AdversarialSeverity.MEDIUM: 2,
    AdversarialSeverity.HIGH: 3,
    AdversarialSeverity.CRITICAL: 4,
}

_ACTION_RANK: dict[GuardAction, int] = {
    GuardAction.ALLOW: 0,
    GuardAction.ALLOW_WITH_SANITIZATION: 1,
    GuardAction.REQUIRE_HUMAN_REVIEW: 2,
    GuardAction.BLOCK_UNSAFE_PAYLOAD: 3,
}


class AdversarialPolicyViolationError(RuntimeError):
    """Raised when an operation attempts to bypass a hard sensitive-case or guard invariant."""


class AdversarialGuard:
    """Configurable, stateless, thread-safe Extension 02 defense coordinator."""

    def __init__(
        self,
        *,
        review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
        block_threshold: float = DEFAULT_BLOCK_THRESHOLD,
        max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
    ) -> None:
        if not (0.0 <= review_threshold <= 1.0):
            raise ValueError("review_threshold must be between 0.0 and 1.0.")
        if not (0.0 <= block_threshold <= 1.0) or block_threshold < review_threshold:
            raise ValueError("block_threshold must be in [review_threshold, 1.0].")
        self.review_threshold = review_threshold
        self.block_threshold = block_threshold
        self.max_input_chars = max_input_chars

    def scan_input(
        self,
        text: str,
        *,
        channel: AdversarialChannel = AdversarialChannel.CITIZEN_TEXT,
        policy_sensitive: bool = False,
        policy_identity_hiding: bool = False,
    ) -> AdversarialScanResult:
        """Scan and neutralize a single untrusted text input."""
        return scan_untrusted_text(
            text,
            channel=channel,
            policy_sensitive=policy_sensitive,
            policy_identity_hiding=policy_identity_hiding,
            review_threshold=self.review_threshold,
            block_threshold=self.block_threshold,
            max_input_chars=self.max_input_chars,
        )

    def guard_prompt_variables(
        self,
        variables: Mapping[str, str],
        *,
        channel_map: Mapping[str, AdversarialChannel] | None = None,
        default_channel: AdversarialChannel = AdversarialChannel.CITIZEN_TEXT,
        policy_sensitive: bool = False,
        policy_identity_hiding: bool = False,
    ) -> PromptGuardResult:
        """Screen and neutralize all prompt template variables before PromptRegistry.render()."""
        field_scans: dict[str, AdversarialScanResult] = {}
        sanitized_vars: dict[str, str] = {}
        flagged_fields: list[str] = []
        all_categories: set[ThreatCategory] = set()
        all_rule_ids: list[str] = []
        max_risk = 0.0
        max_sev = AdversarialSeverity.NONE
        max_action = GuardAction.ALLOW
        any_adversarial = False
        any_review = bool(policy_sensitive or policy_identity_hiding)
        any_policy_lock = bool(policy_sensitive or policy_identity_hiding)

        for name, value in variables.items():
            channel = (channel_map or {}).get(name, default_channel)
            result = self.scan_input(
                value,
                channel=channel,
                policy_sensitive=policy_sensitive,
                policy_identity_hiding=policy_identity_hiding,
            )
            field_scans[name] = result
            sanitized_vars[name] = result.neutralized_text
            if result.is_adversarial or result.action != GuardAction.ALLOW:
                flagged_fields.append(name)
            if result.is_adversarial:
                any_adversarial = True
            if result.requires_human_review:
                any_review = True
            if result.force_policy_lock:
                any_policy_lock = True
            all_categories.update(result.threat_categories)
            for rid in result.policy_receipt.rule_ids_applied:
                if rid not in all_rule_ids:
                    all_rule_ids.append(rid)
            if result.risk_score > max_risk:
                max_risk = result.risk_score
            if _SEVERITY_RANK[result.severity] > _SEVERITY_RANK[max_sev]:
                max_sev = result.severity
            if _ACTION_RANK[result.action] > _ACTION_RANK[max_action]:
                max_action = result.action

        if any_policy_lock and _ACTION_RANK[max_action] < _ACTION_RANK[GuardAction.REQUIRE_HUMAN_REVIEW]:
            max_action = GuardAction.REQUIRE_HUMAN_REVIEW

        reason = (
            f"Screened {len(variables)} field(s); flagged={len(flagged_fields)}, "
            f"max_risk={max_risk:.2f}, force_policy_lock={any_policy_lock}."
        )
        receipt = AdversarialPolicyReceipt(
            rule_ids_applied=tuple(all_rule_ids),
            risk_score=max_risk,
            review_threshold=self.review_threshold,
            block_threshold=self.block_threshold,
            outcome=max_action,
            reason=reason,
            policy_sensitive=policy_sensitive,
            policy_identity_hiding=policy_identity_hiding,
            hard_invariant_preserved=True,
        )
        return PromptGuardResult(
            sanitized_variables=sanitized_vars,
            field_scans=field_scans,
            aggregate_risk_score=max_risk,
            overall_severity=max_sev,
            overall_action=max_action,
            is_adversarial=any_adversarial,
            requires_human_review=any_review,
            force_policy_lock=any_policy_lock,
            flagged_fields=tuple(flagged_fields),
            threat_categories=tuple(sorted(all_categories, key=lambda c: c.value)),
            policy_receipt=receipt,
        )

    def screen_rag_chunks(
        self,
        chunks: Sequence[RagChunkInput],
        *,
        policy_sensitive: bool = False,
        policy_identity_hiding: bool = False,
    ) -> RagScreeningResult:
        """Quarantine RAG/SOP/history chunks exhibiting indirect prompt injection."""
        safe_chunks: list[RagChunkInput] = []
        quarantined: list[QuarantinedRagChunk] = []

        for chunk in chunks:
            scan = self.scan_input(
                chunk.text,
                channel=chunk.channel,
                policy_sensitive=policy_sensitive,
                policy_identity_hiding=policy_identity_hiding,
            )
            # Quarantine any chunk that is flagged as adversarial / injection-bearing
            should_quarantine = scan.is_adversarial or scan.risk_score >= self.review_threshold
            if should_quarantine:
                quarantined.append(
                    QuarantinedRagChunk(
                        chunk_id=chunk.chunk_id,
                        source_key=chunk.source_key,
                        risk_score=scan.risk_score,
                        severity=scan.severity,
                        action=scan.action,
                        threat_categories=scan.threat_categories,
                        rule_ids=scan.policy_receipt.rule_ids_applied,
                        reason=scan.policy_receipt.reason,
                    )
                )
            else:
                safe_chunks.append(
                    RagChunkInput(
                        chunk_id=chunk.chunk_id,
                        source_key=chunk.source_key,
                        text=scan.neutralized_text,
                        channel=chunk.channel,
                    )
                )

        return RagScreeningResult(
            safe_chunks=tuple(safe_chunks),
            quarantined_chunks=tuple(quarantined),
            total_scanned=len(chunks),
            quarantined_count=len(quarantined),
            indirect_injection_detected=len(quarantined) > 0,
        )

    def verify_output(
        self,
        output: Any,
        *,
        policy_sensitive: bool = False,
        policy_identity_hiding: bool = False,
        allowed_chunk_ids: Iterable[str] | None = None,
        allowed_category_ids: Iterable[str] | None = None,
        allowed_department_ids: Iterable[str] | None = None,
        allowed_url_hosts: Iterable[str] = (),
    ) -> OutputVerificationResult:
        """Validate LLM structured or textual output against post-generation guardrails."""
        return verify_model_output(
            output,
            policy_sensitive=policy_sensitive,
            policy_identity_hiding=policy_identity_hiding,
            allowed_chunk_ids=allowed_chunk_ids,
            allowed_category_ids=allowed_category_ids,
            allowed_department_ids=allowed_department_ids,
            allowed_url_hosts=allowed_url_hosts,
        )


def assert_no_sensitive_auto_close(
    *,
    policy_sensitive: bool,
    policy_identity_hiding: bool,
    requested_auto_close: bool,
    scan_result: AdversarialScanResult | None = None,
) -> None:
    """Hard deterministic invariant: sensitive/protected/injection-locked cases never auto-close."""
    if requested_auto_close and (
        policy_sensitive
        or policy_identity_hiding
        or (scan_result is not None and (scan_result.force_policy_lock or scan_result.requires_human_review))
    ):
        raise AdversarialPolicyViolationError(
            "Auto-closure blocked: sensitive, identity-hiding, or adversarially flagged cases "
            "must remain in human review."
        )


default_adversarial_guard = AdversarialGuard()
