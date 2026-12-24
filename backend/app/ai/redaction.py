"""Deterministic PII minimization and redaction prior to outbound LLM calls.

Limitations (by design for deterministic regex-based redaction):
- Regex patterns reliably mask structured identifiers (emails, Indian phones, Aadhaar-like
  12-digit IDs, PAN numbers, labeled government/bank IDs, secrets/tokens) and explicit
  self-identification phrases across English, Hindi, and Marathi.
- Unstructured narrative personal names without cue phrases or arbitrary informal
  transliterations may not always be detected by pattern matching alone. For
  ``sensitive`` or ``identity_hiding`` grievances, callers must use ``STRICT_PROTECTED``
  mode alongside Phase 3 authorization & DB identity-hiding controls.
"""

import re

from app.ai.contracts import RedactionMode, RedactionResult, RedactionSummary

_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{10,}|Bearer\s+[A-Za-z0-9._-]+|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|"
    r"(?:api[_-]?key|secret|password|token)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_AADHAAR_RE = re.compile(
    r"(?<![0-9\u0966-\u096f])[0-9\u0966-\u096f]{4}[\s-]?[0-9\u0966-\u096f]{4}[\s-]?[0-9\u0966-\u096f]{4}(?![0-9\u0966-\u096f])"
)
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+91[\s-]?)?[0\u0966]?[6-9\u096c-\u096f][0-9\u0966-\u096f]{4}[\s-]?[0-9\u0966-\u096f]{5}(?![0-9\u0966-\u096f])"
)
_LABELED_ID_RE = re.compile(
    r"\b(?:citizen[_\s-]?id|user[_\s-]?id|applicant[_\s-]?id|voter[_\s-]?id|epic[_\s-]?(?:no|id)|"
    r"passport[_\s-]?(?:no|number)|ration[_\s-]?card(?:[_\s-]?no)?|driving[_\s-]?licen[cs]e|"
    r"bank[_\s-]?account(?:[_\s-]?no)?|ifsc(?:\s*code)?)"
    r"\s*[:=#-]?\s*[A-Za-z0-9-]{4,36}\b",
    re.IGNORECASE,
)
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)

# Multilingual strict-mode self-identification and home-address heuristics (EN / HI / MR)
_STRICT_NAME_PHRASE_RE = re.compile(
    r"(?:"
    r"\b(?:my name is|i am|myself|this is|signed by|complainant name\s*[:=-])\s+[A-Za-z][A-Za-z.\s]{1,40}(?=[,.;!\n]|$|\s+(?:from|at|in|and|reporting|complaining|facing)\b)"
    r"|(?:मेरा नाम|मैं)\s+[^\n,।.!?;]{2,35}?(?=\s*(?:है|हैं|हूँ|हूं|बोल|,|।|\n|$))"
    r"|(?:माझे नाव|माझं नाव|मी)\s+[^\n,।.!?;]{2,35}?(?=\s*(?:आहे|बोलत|,|।|\n|$))"
    r"|\b(?:mera naam|mazhe naav|majhe nav)\s+[A-Za-z\s]{2,35}?(?=[,.;!\n]|$|\s+(?:hai|aahe|from)\b)"
    r")",
    re.IGNORECASE,
)
_STRICT_ADDRESS_PHRASE_RE = re.compile(
    r"(?:"
    r"\b(?:resident of|residing at|my address is|address\s*[:=-]|house no\.?|flat no\.?|s/o|d/o|w/o|c/o)\s*[^\n.;।]{2,80}"
    r"|(?:मेरा पता|पता\s*[:=-]|माझा पत्ता|राहणार)\s*[^\n.;।]{2,80}"
    r"|\b(?:pin(?:\s*code)?|postal\s*code|पिन(?:\s*कोड)?)\s*[:=-]?\s*[1-9]\d{5}\b"
    r")",
    re.IGNORECASE,
)


def resolve_redaction_mode(
    *,
    policy_sensitive: bool = False,
    policy_identity_hiding: bool = False,
    explicit_mode: RedactionMode | None = None,
) -> RedactionMode:
    """Force STRICT_PROTECTED whenever policy marks the grievance sensitive or identity-hiding."""
    if policy_sensitive or policy_identity_hiding:
        return RedactionMode.STRICT_PROTECTED
    return explicit_mode or RedactionMode.STANDARD


def _sub_and_count(pattern: re.Pattern[str], replacement: str, text: str) -> tuple[str, int]:
    return pattern.subn(replacement, text)


def redact_text(
    text: str,
    *,
    mode: RedactionMode = RedactionMode.STANDARD,
) -> RedactionResult:
    """Redact credentials and personal identifiers while preserving grievance semantics."""
    if not text:
        return RedactionResult(
            redacted_text="",
            summary=RedactionSummary(
                mode=mode,
                redactions_applied=0,
                original_length=0,
                redacted_length=0,
            ),
        )

    working = text
    working, secret_count = _sub_and_count(_SECRET_RE, "[REDACTED_SECRET]", working)
    working, email_count = _sub_and_count(_EMAIL_RE, "[REDACTED_EMAIL]", working)
    working, labeled_count = _sub_and_count(_LABELED_ID_RE, "[REDACTED_ID]", working)
    working, aadhaar_count = _sub_and_count(_AADHAAR_RE, "[REDACTED_AADHAAR]", working)
    working, phone_count = _sub_and_count(_PHONE_RE, "[REDACTED_PHONE]", working)
    working, pan_count = _sub_and_count(_PAN_RE, "[REDACTED_PAN]", working)

    strict_markers = 0
    if mode == RedactionMode.STRICT_PROTECTED:
        working, uuid_count = _sub_and_count(_UUID_RE, "[REDACTED_ID]", working)
        labeled_count += uuid_count
        working, name_hits = _sub_and_count(
            _STRICT_NAME_PHRASE_RE, "[REDACTED_PERSON]", working
        )
        working, addr_hits = _sub_and_count(
            _STRICT_ADDRESS_PHRASE_RE, "[REDACTED_LOCATION]", working
        )
        strict_markers = name_hits + addr_hits

    total_redactions = (
        secret_count
        + email_count
        + phone_count
        + aadhaar_count
        + pan_count
        + labeled_count
        + strict_markers
    )

    return RedactionResult(
        redacted_text=working,
        summary=RedactionSummary(
            mode=mode,
            redactions_applied=total_redactions,
            email_count=email_count,
            phone_count=phone_count,
            aadhaar_like_count=aadhaar_count,
            pan_like_count=pan_count,
            identifier_count=labeled_count,
            secret_token_count=secret_count,
            strict_identity_marker_count=strict_markers,
            original_length=len(text),
            redacted_length=len(working),
        ),
    )


def redact_grievance_text(
    text: str,
    *,
    policy_sensitive: bool = False,
    policy_identity_hiding: bool = False,
    explicit_mode: RedactionMode | None = None,
) -> RedactionResult:
    """Apply policy-aware PII minimization before building an outbound AI prompt."""
    mode = resolve_redaction_mode(
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        explicit_mode=explicit_mode,
    )
    return redact_text(text, mode=mode)
