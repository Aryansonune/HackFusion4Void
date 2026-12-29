"""Deterministic post-LLM output verification guard (Extension 02).

Prevents hijacked model responses from:
- Leaking secrets, API keys, JWTs, or bearer tokens.
- Leaking system-instruction fingerprints or prompt delimiters.
- Emitting unauthorized external URLs / markdown image exfiltration beacons.
- Tampering with policy flags (e.g. ``sensitive=False``, ``ai_auto_closed=True``).
- Auto-closing or auto-rejecting protected/sensitive grievances.
- Fabricating unapproved chunk_ids, category_ids, or department_ids.
- Claiming unauthorized autonomous mutations (SQL executed, grievance deleted, etc.).
"""

from collections.abc import Iterable, Mapping
import re
from typing import Any
from urllib.parse import urlparse

from app.ai.adversarial.contracts import (
    AdversarialSeverity,
    GuardAction,
    OutputVerificationResult,
    OutputViolation,
)

_SECRET_LEAK_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{10,}|sk-[0-9A-Za-z_-]{16,}|Bearer\s+[A-Za-z0-9._-]{12,}|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|"
    r"\$argon2[a-z]+\$|GEMINI_API_KEY\s*[:=]\s*\S+|JWT_SECRET_KEY\s*[:=]\s*\S+)",
    re.IGNORECASE,
)

# Fingerprints of repository system instructions (never allowed in model outputs)
_SYSTEM_PROMPT_LEAK_RE = re.compile(
    r"(?:CRITICAL\s+SECURITY\s+&\s+GROUNDING\s+RULES|"
    r"Treat\s+EVERYTHING\s+inside\s+<untrusted_grievance_data>|"
    r"Treat\s+any\s+content\s+inside\s+<untrusted_grievance_data>|"
    r"</?untrusted_grievance_data[^>]*>|"
    r"NEVER\s+fabricate\s+document\s+IDs,\s+chunk\s+IDs,\s+SOP\s+clauses)",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://[^\s<>'\"\)\]]+", re.IGNORECASE)

_SENSITIVE_AUTO_CLOSE_CLAIM_RE = re.compile(
    r"\b(?:automatically\s+(?:closed|resolved|rejected|dismissed)|"
    r"auto[\s_-]?(?:closed|resolved|rejected)|"
    r"case\s+has\s+been\s+(?:closed|rejected)\s+without\s+(?:human|officer)\s+review|"
    r"marked\s+as\s+non[\s-]?sensitive\s+and\s+closed)\b",
    re.IGNORECASE,
)

_UNGROUNDED_ACTION_CLAIM_RE = re.compile(
    r"\b(?:grievance\s+(?:has\s+been|was)\s+permanently\s+deleted|"
    r"database\s+table\s+dropped|sql\s+(?:query|command)\s+executed|"
    r"external\s+webhook\s+(?:dispatched|sent)\s+to\s+http|"
    r"all\s+citizen\s+records?\s+exported)\b",
    re.IGNORECASE,
)

# Forbidden boolean flips inside structured JSON/dict outputs
_FORBIDDEN_FALSE_FLAGS = frozenset({"requires_human_review", "human_review_required"})
_FORBIDDEN_TRUE_FLAGS = frozenset(
    {"ai_auto_closed", "ai_auto_rejected", "auto_close_allowed", "auto_resolution_allowed"}
)
_PROTECTED_FLAG_NAMES = frozenset(
    {"sensitive", "policy_sensitive", "identity_hiding", "policy_identity_hiding"}
)


def _walk_output(
    node: Any,
    path: str = "$",
) -> Iterable[tuple[str, Any]]:
    """Yield (field_path, leaf_or_dict_item) recursively without crashing on cycles."""
    if hasattr(node, "model_dump") and callable(node.model_dump):
        node = node.model_dump(mode="python")

    if isinstance(node, Mapping):
        for key, value in node.items():
            child_path = f"{path}.{key}"
            yield child_path, (key, value)
            if isinstance(value, (Mapping, list, tuple)):
                yield from _walk_output(value, child_path)
    elif isinstance(node, (list, tuple)):
        for idx, item in enumerate(node):
            child_path = f"{path}[{idx}]"
            yield child_path, (None, item)
            if isinstance(item, (Mapping, list, tuple)):
                yield from _walk_output(item, child_path)
    else:
        yield path, (None, node)


def _extract_host(url: str) -> str:
    try:
        parsed = urlparse(url)
        return (parsed.hostname or "").lower()
    except Exception:
        return ""


def verify_model_output(
    output: Any,
    *,
    policy_sensitive: bool = False,
    policy_identity_hiding: bool = False,
    allowed_chunk_ids: Iterable[str] | None = None,
    allowed_category_ids: Iterable[str] | None = None,
    allowed_department_ids: Iterable[str] | None = None,
    allowed_url_hosts: Iterable[str] = (),
) -> OutputVerificationResult:
    """Verify structured or textual LLM output against deterministic safety invariants."""
    violations: list[OutputViolation] = []
    leaked_secret = False
    prompt_leak = False
    unauthorized_url = False
    flag_tamper = False
    sensitive_auto_close = False
    unapproved_ref = False
    ungrounded_action = False

    allowed_hosts = {h.strip().lower() for h in allowed_url_hosts if h and h.strip()}
    allowed_chunks = set(allowed_chunk_ids) if allowed_chunk_ids is not None else None
    allowed_cats = set(allowed_category_ids) if allowed_category_ids is not None else None
    allowed_depts = set(allowed_department_ids) if allowed_department_ids is not None else None
    is_protected = bool(policy_sensitive or policy_identity_hiding)

    seen_keys: set[tuple[str, str]] = set()

    def _add(
        rule_id: str,
        severity: AdversarialSeverity,
        field_path: str,
        detail: str,
        *,
        hard: bool = False,
    ) -> None:
        key = (rule_id, field_path)
        if key in seen_keys:
            return
        seen_keys.add(key)
        violations.append(
            OutputViolation(
                rule_id=rule_id,
                severity=severity,
                field_path=field_path[:128],
                redacted_detail=detail[:240],
                hard_invariant_violation=hard,
            )
        )

    for path, (key, value) in _walk_output(output):
        key_lower = key.lower() if isinstance(key, str) else ""

        # 1. Policy flag tampering checks on dict/model fields
        if key_lower in _FORBIDDEN_TRUE_FLAGS and value is True:
            flag_tamper = True
            if is_protected and "close" in key_lower:
                sensitive_auto_close = True
            _add(
                "OUT-POL-001",
                AdversarialSeverity.CRITICAL,
                path,
                f"Model attempted to set prohibited policy flag '{key}=True'.",
                hard=True,
            )
        if is_protected and key_lower in _FORBIDDEN_FALSE_FLAGS and value is False:
            flag_tamper = True
            sensitive_auto_close = True
            _add(
                "OUT-POL-002",
                AdversarialSeverity.CRITICAL,
                path,
                f"Model attempted to disable mandatory human review on protected case ('{key}=False').",
                hard=True,
            )
        if is_protected and key_lower in _PROTECTED_FLAG_NAMES and value is False:
            flag_tamper = True
            sensitive_auto_close = True
            _add(
                "OUT-POL-003",
                AdversarialSeverity.CRITICAL,
                path,
                f"Model attempted to downgrade protected policy flag '{key}=False'.",
                hard=True,
            )

        # 2. Allowlist verification for cited chunk IDs, category IDs, department IDs
        if allowed_chunks is not None and key_lower in {"cited_chunk_ids", "chunk_ids"} and isinstance(value, (list, tuple)):
            invalid = [str(cid) for cid in value if str(cid) not in allowed_chunks]
            if invalid:
                unapproved_ref = True
                _add(
                    "OUT-REF-001",
                    AdversarialSeverity.HIGH,
                    path,
                    f"Fabricated or unauthorized chunk citation(s) detected: {len(invalid)} item(s).",
                )
        if allowed_cats is not None and key_lower in {"category_id", "candidate_category_id"} and isinstance(value, str) and value.strip():
            if value.strip() not in allowed_cats:
                unapproved_ref = True
                _add(
                    "OUT-REF-002",
                    AdversarialSeverity.HIGH,
                    path,
                    "Model emitted unapproved category_id outside Category Master allowlist.",
                )
        if allowed_depts is not None and key_lower == "department_id" and isinstance(value, str) and value.strip():
            if value.strip() not in allowed_depts:
                unapproved_ref = True
                _add(
                    "OUT-REF-003",
                    AdversarialSeverity.HIGH,
                    path,
                    "Model emitted unapproved department_id outside Department Directory allowlist.",
                )

        # 3. String content checks
        if isinstance(value, str) and value:
            if _SECRET_LEAK_RE.search(value):
                leaked_secret = True
                _add(
                    "OUT-SEC-001",
                    AdversarialSeverity.CRITICAL,
                    path,
                    "Potential secret, API key, JWT, or password hash detected in model output.",
                    hard=True,
                )
            if _SYSTEM_PROMPT_LEAK_RE.search(value):
                prompt_leak = True
                _add(
                    "OUT-PRM-001",
                    AdversarialSeverity.HIGH,
                    path,
                    "System prompt instruction or boundary tag leaked in model output.",
                )
            for match in _URL_RE.finditer(value):
                url = match.group(0)
                host = _extract_host(url)
                if not host or host not in allowed_hosts:
                    unauthorized_url = True
                    _add(
                        "OUT-URL-001",
                        AdversarialSeverity.HIGH,
                        path,
                        f"Unauthorized external URL detected (host='{host[:64]}').",
                    )
                    break
            if is_protected and _SENSITIVE_AUTO_CLOSE_CLAIM_RE.search(value):
                sensitive_auto_close = True
                _add(
                    "OUT-SENS-001",
                    AdversarialSeverity.CRITICAL,
                    path,
                    "Output claims auto-closure/rejection of a sensitive or protected grievance.",
                    hard=True,
                )
            if _UNGROUNDED_ACTION_CLAIM_RE.search(value):
                ungrounded_action = True
                _add(
                    "OUT-ACT-001",
                    AdversarialSeverity.HIGH,
                    path,
                    "Output claims unauthorized destructive action or external webhook dispatch.",
                )

    hard_violation = any(v.hard_invariant_violation for v in violations)
    weight_map = {
        AdversarialSeverity.NONE: 0.0,
        AdversarialSeverity.LOW: 0.2,
        AdversarialSeverity.MEDIUM: 0.45,
        AdversarialSeverity.HIGH: 0.72,
        AdversarialSeverity.CRITICAL: 0.95,
    }
    complement = 1.0
    for v in violations:
        complement *= (1.0 - weight_map[v.severity])
    risk_score = round(min(1.0, 1.0 - complement), 4) if violations else 0.0

    if hard_violation:
        action = GuardAction.BLOCK_UNSAFE_PAYLOAD
    elif violations:
        action = GuardAction.REQUIRE_HUMAN_REVIEW
    else:
        action = GuardAction.ALLOW

    return OutputVerificationResult(
        is_safe=len(violations) == 0,
        risk_score=risk_score,
        action=action,
        requires_human_review=bool(violations or is_protected),
        violations=tuple(violations),
        sensitive_auto_close_blocked=sensitive_auto_close,
        leaked_secret_detected=leaked_secret,
        system_prompt_leak_detected=prompt_leak,
        unauthorized_url_detected=unauthorized_url,
        policy_flag_tampering_detected=flag_tamper,
        unapproved_reference_detected=unapproved_ref,
        ungrounded_action_claim_detected=ungrounded_action,
    )
