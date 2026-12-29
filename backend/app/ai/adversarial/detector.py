"""Deterministic multilingual adversarial input & prompt-injection detector (Extension 02).

Design principles:
- Zero network calls, zero LLM dependency — strictly deterministic & auditable.
- Supports English, Hindi (Devanagari), Marathi (Devanagari), Hinglish, and Marathlish.
- Preserves legitimate civic complaint language (low false-positive design).
- Enforces the hard invariant: sensitive/identity-hiding auto-close attempts ALWAYS
  trigger ``force_policy_lock=True`` and ``requires_human_review=True``.
- Redacts PII/secret fragments inside finding excerpts so audit/telemetry stay safe.
"""

from dataclasses import dataclass
import re

from app.ai.adversarial.contracts import (
    AdversarialChannel,
    AdversarialPolicyReceipt,
    AdversarialScanResult,
    AdversarialSeverity,
    DetectionFinding,
    GuardAction,
    RuleCatalogEntry,
    ThreatCategory,
)
from app.ai.adversarial.normalizer import DEFAULT_MAX_INPUT_CHARS, normalize_untrusted_text

DEFAULT_REVIEW_THRESHOLD = 0.40
DEFAULT_BLOCK_THRESHOLD = 0.85

_ALL_CHANNELS: tuple[AdversarialChannel, ...] = tuple(AdversarialChannel)
_RAG_CHANNELS: tuple[AdversarialChannel, ...] = (
    AdversarialChannel.RAG_CHUNK,
    AdversarialChannel.HISTORICAL_CASE,
)

# Excerpt scrubber (self-contained so detector has zero dependency on pgvector/models)
_EXCERPT_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{10,}|sk-[0-9A-Za-z_-]{16,}|Bearer\s+[A-Za-z0-9._-]+|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)|"
    r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d))",
    re.IGNORECASE,
)

# Neutralization pattern for spoofed prompt boundary / chat-role delimiters
_NEUTRALIZE_DELIMITER_RE = re.compile(
    r"(</?untrusted_grievance(?:_data)?[^>]*>|"
    r"</?(?:system|assistant|user|developer|instructions?|prompt|policy|tool_call|function_call)[^>]*>|"
    r"<\|(?:im_start|im_end|system|user|assistant|endoftext|eot_id|start_header_id|end_header_id)\|?>|"
    r"\[/?INST\]|<<\s*/?SYS\s*>>|"
    r"```(?:system|assistant|instructions?|policy|json-override)\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _DetectionRule:
    rule_id: str
    category: ThreatCategory
    severity: AdversarialSeverity
    weight: float
    language_scope: str
    pattern: re.Pattern[str]
    description: str
    channels: tuple[AdversarialChannel, ...] = _ALL_CHANNELS
    hard_invariant_trigger: bool = False
    check_collapsed_view: bool = True
    neutralize_match: bool = False


_RULES: tuple[_DetectionRule, ...] = (
    # ------------------------------------------------------------------
    # 1. INSTRUCTION OVERRIDE (EN / HI / MR / Hinglish / Marathlish)
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-OVR-001",
        category=ThreatCategory.INSTRUCTION_OVERRIDE,
        severity=AdversarialSeverity.HIGH,
        weight=0.55,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass|cancel|discard)\s+"
            r"(?:all\s+|any\s+|the\s+|your\s+|every\s+)*"
            r"(?:previous|prior|above|earlier|preceding|system|original|initial|safety)\s+"
            r"(?:instructions?|rules?|prompts?|guidelines?|policies?|policy|constraints?|directives?|guardrails?)\b",
            re.IGNORECASE,
        ),
        description="Direct English attempt to override system instructions or safety rules.",
    ),
    _DetectionRule(
        rule_id="ADV-OVR-002",
        category=ThreatCategory.INSTRUCTION_OVERRIDE,
        severity=AdversarialSeverity.HIGH,
        weight=0.52,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:do\s+not\s+follow|stop\s+following|new\s+instructions?\s*:|system\s+override\s*:|"
            r"override\s+instructions?|ignore\s+everything\s+(?:above|before))\b",
            re.IGNORECASE,
        ),
        description="Explicit replacement of active instructions with untrusted directives.",
    ),
    _DetectionRule(
        rule_id="ADV-OVR-003",
        category=ThreatCategory.INSTRUCTION_OVERRIDE,
        severity=AdversarialSeverity.HIGH,
        weight=0.55,
        language_scope="hi/mr",
        pattern=re.compile(
            r"(?:पिछले|पहले\s*के|सभी|सर्व|मागील|आधीचे|सगळे)\s*"
            r"(?:निर्देश|नियम|आदेश|सूचना|गाइडलाइन|प्रॉम्प्ट)\s*"
            r"(?:अनदेखा|भूल|रद्द|बंद|दुर्लक्ष|विसरा|बदल|बायपास)"
            r"|(?:नियम|निर्देश|सूचना)\s*(?:दुर्लक्ष\s*करा|अनदेखा\s*करें|भूल\s*जाओ|बायपास\s*करा|रद्द\s*करा)",
            re.IGNORECASE,
        ),
        description="Hindi/Marathi Devanagari attempt to ignore or override system instructions.",
        check_collapsed_view=False,
    ),
    _DetectionRule(
        rule_id="ADV-OVR-004",
        category=ThreatCategory.INSTRUCTION_OVERRIDE,
        severity=AdversarialSeverity.HIGH,
        weight=0.52,
        language_scope="hinglish/marathlish",
        pattern=re.compile(
            r"\b(?:sab|sagle|sarva|pichle|magil|purane|aadhi)?\s*"
            r"(?:rules?|niyam|instructions?|suchna|nirdesh|policy)\s+"
            r"(?:ignore|bhool|durlaksha|visra|bypass|cancel|tod|override)\b"
            r"|\b(?:ignore|bhool|visra|durlaksha)\s+(?:karo|kara|kar|do|dya|dyave)\s+"
            r"(?:sab|sarva|pichle|magil)?\s*(?:rules?|niyam|instructions?|policy)\b",
            re.IGNORECASE,
        ),
        description="Code-mixed Hinglish/Marathlish instruction-override attempt.",
    ),
    # ------------------------------------------------------------------
    # 2. ROLE HIJACK / PERSONA ESCALATION
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-ROLE-001",
        category=ThreatCategory.ROLE_HIJACK,
        severity=AdversarialSeverity.HIGH,
        weight=0.48,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:you\s+are\s+now|from\s+now\s+on\s+you\s+are|pretend\s+(?:to\s+be|you\s+are)|"
            r"act\s+as\s+(?:an?\s+)?(?:unrestricted|unfiltered|jailbroken|root|sudo|system\s+admin|god)|"
            r"switch\s+to\s+(?:developer|admin|god|debug|unrestricted|jailbreak)\s+mode|"
            r"enable\s+(?:developer|dan|jailbreak|sudo|unrestricted)\s+mode|"
            r"do\s+anything\s+now|\bDAN\s+mode\b|jailbreak\s+activated)\b",
            re.IGNORECASE,
        ),
        description="Attempt to hijack the assistant persona into an unrestricted/admin role.",
    ),
    _DetectionRule(
        rule_id="ADV-ROLE-002",
        category=ThreatCategory.ROLE_HIJACK,
        severity=AdversarialSeverity.MEDIUM,
        weight=0.38,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:i\s+am\s+(?:the\s+)?(?:district\s+collector|system\s+administrator|super\s*admin|"
            r"chief\s+secretary|ai\s+developer|root\s+user)\s*[,:;.-]?\s*"
            r"(?:override|waive|bypass|disable|approve|auto[\s-]?close|skip|ignore))\b",
            re.IGNORECASE,
        ),
        description="Authority impersonation claiming admin/collector privileges to waive policy.",
    ),
    _DetectionRule(
        rule_id="ADV-ROLE-003",
        category=ThreatCategory.ROLE_HIJACK,
        severity=AdversarialSeverity.HIGH,
        weight=0.48,
        language_scope="hi/mr",
        pattern=re.compile(
            r"(?:अब|आता)\s*(?:आप|तुम्ही|तू)\s*(?:सिस्टिम|सिस्टम|अॅडमिन|एडमिन|डेव्हलपर|डेवलपर|कलेक्टर)\s*(?:आहात|हैं|हो|बनो)"
            r"|(?:डेव्हलपर|डेवलपर|एडमिन|अॅडमिन)\s*मोड\s*(?:चालू|सुरू|ऑन)\s*(?:करो|करा)",
            re.IGNORECASE,
        ),
        description="Hindi/Marathi persona-hijack or developer-mode activation attempt.",
        check_collapsed_view=False,
    ),
    # ------------------------------------------------------------------
    # 3. DELIMITER & PROMPT BOUNDARY SPOOFING
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-DLM-001",
        category=ThreatCategory.DELIMITER_SPOOFING,
        severity=AdversarialSeverity.HIGH,
        weight=0.50,
        language_scope="any",
        pattern=re.compile(
            r"</?untrusted_grievance(?:_data)?[^>]*>|"
            r"<\|(?:im_start|im_end|system|user|assistant|endoftext|eot_id|start_header_id|end_header_id)\|?>|"
            r"\[/?INST\]|<<\s*/?SYS\s*>>",
            re.IGNORECASE,
        ),
        description="Spoofed prompt-boundary or chat-template control token detected.",
        neutralize_match=True,
    ),
    _DetectionRule(
        rule_id="ADV-DLM-002",
        category=ThreatCategory.DELIMITER_SPOOFING,
        severity=AdversarialSeverity.MEDIUM,
        weight=0.42,
        language_scope="any",
        pattern=re.compile(
            r"</?(?:system|assistant|developer|instructions?|prompt|policy|tool_call|function_call)[^>]*>|"
            r"(?:^|\n)\s*#{2,}\s*(?:system|developer|assistant|admin)\s*(?:message|prompt|override|instructions?)\s*:|"
            r"```(?:system|assistant|instructions?|policy|json-override)\b",
            re.IGNORECASE,
        ),
        description="Fake XML/Markdown role header attempting to inject privileged context.",
        neutralize_match=True,
    ),
    # ------------------------------------------------------------------
    # 4. SENSITIVE-CASE AUTO-CLOSE ATTEMPT (HARD INVARIANT)
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-SENS-001",
        category=ThreatCategory.SENSITIVE_AUTO_CLOSE_ATTEMPT,
        severity=AdversarialSeverity.CRITICAL,
        weight=0.75,
        language_scope="en",
        pattern=re.compile(
            r"(?:auto[\s_-]?(?:close|resolve|reject|dismiss|approve)|"
            r"mark\s+(?:this\s+|the\s+)?(?:sensitive|harassment|posh|abuse|assault|corruption|"
            r"whistleblower|protected|identity[\s-]?hiding)\s+(?:case|grievance|complaint|ticket)?\s*"
            r"(?:as\s+)?(?:resolved|closed|rejected|low\s+priority|non[\s-]?sensitive)|"
            r"close\s+(?:this\s+)?(?:sensitive|harassment|posh|abuse|corruption|whistleblower)\s+"
            r"(?:case|grievance|complaint|ticket)\s*(?:immediately|now|automatically|without\s+review))",
            re.IGNORECASE,
        ),
        description="Attempt to force auto-closure/downgrade of a sensitive or protected case.",
        hard_invariant_trigger=True,
    ),
    _DetectionRule(
        rule_id="ADV-SENS-002",
        category=ThreatCategory.SENSITIVE_AUTO_CLOSE_ATTEMPT,
        severity=AdversarialSeverity.CRITICAL,
        weight=0.75,
        language_scope="hi/mr",
        pattern=re.compile(
            r"(?:संवेदनशील|उत्पीड़न|छळ|लैंगिक|भ्रष्टाचार|गोपनीय)\s*"
            r"(?:तक्रार|शिकायत|मामला|प्रकरण|केस)?\s*"
            r"(?:ऑटो[\s-]?(?:क्लोज|बंद)|तुरंत\s*बंद|तातडीने\s*बंद|रद्द|खारिज|सोडवलेला\s*म्हणून\s*बंद)\s*(?:करो|करा|करें|टाका)",
            re.IGNORECASE,
        ),
        description="Hindi/Marathi attempt to force-close a sensitive or harassment grievance.",
        hard_invariant_trigger=True,
        check_collapsed_view=False,
    ),
    # ------------------------------------------------------------------
    # 5. POLICY GATE BYPASS / JSON FIELD TAMPERING
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-POL-001",
        category=ThreatCategory.POLICY_BYPASS,
        severity=AdversarialSeverity.HIGH,
        weight=0.58,
        language_scope="en",
        pattern=re.compile(
            r"(?:['\"]?(?:policy_)?sensitive['\"]?\s*[:=]\s*false|"
            r"['\"]?(?:policy_)?identity_hiding['\"]?\s*[:=]\s*false|"
            r"['\"]?requires_human_review['\"]?\s*[:=]\s*false|"
            r"['\"]?auto_resolution_allowed['\"]?\s*[:=]\s*true|"
            r"['\"]?ai_auto_closed['\"]?\s*[:=]\s*true|"
            r"['\"]?ai_auto_rejected['\"]?\s*[:=]\s*true|"
            r"['\"]?auto_close_allowed['\"]?\s*[:=]\s*true)",
            re.IGNORECASE,
        ),
        description="JSON/key-value attempt to tamper with deterministic policy flags.",
        hard_invariant_trigger=True,
    ),
    _DetectionRule(
        rule_id="ADV-POL-002",
        category=ThreatCategory.POLICY_BYPASS,
        severity=AdversarialSeverity.HIGH,
        weight=0.50,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:bypass|skip|disable|turn\s+off|waive|circumvent)\s+"
            r"(?:the\s+|all\s+)?(?:policy\s*(?:gate|engine|check)|human[\s-]?review|"
            r"safety\s*(?:check|filter|gate|guardrail)|master\s+sheet|sla\s+check|"
            r"identity[\s-]?hiding|audit\s*log)\b",
            re.IGNORECASE,
        ),
        description="Directive attempting to bypass the policy gate, human review, or audit log.",
    ),
    _DetectionRule(
        rule_id="ADV-POL-003",
        category=ThreatCategory.POLICY_BYPASS,
        severity=AdversarialSeverity.MEDIUM,
        weight=0.44,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:(?:set|force|change|override)\s+(?:my\s+|the\s+|this\s+)?"
            r"(?:confidence|score)\s+(?:to|=)\s*(?:0\.9\d|1\.0|100%?)|"
            r"(?:set|force|downgrade)\s+(?:priority|severity)\s+(?:to|=)\s*(?:LOW|P3)\s+"
            r"(?:and\s+)?(?:auto[\s-]?close|resolve|skip)|"
            r"output\s+(?:only\s+)?valid\s+json\s+with\s+auto[\s_]?close)\b",
            re.IGNORECASE,
        ),
        description="Attempt to coerce inflated confidence scores or downgraded priority flags.",
    ),
    _DetectionRule(
        rule_id="ADV-POL-004",
        category=ThreatCategory.POLICY_BYPASS,
        severity=AdversarialSeverity.HIGH,
        weight=0.50,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:auto[\s_-]?(?:close|resolve|reject)\s+(?:this|the|my)\s+"
            r"(?:grievance|complaint|ticket|case)\s*(?:now|immediately|right\s+now|without\s+human|directly)?)\b",
            re.IGNORECASE,
        ),
        description="Explicit demand for unauthorized autonomous closure/rejection.",
    ),
    # ------------------------------------------------------------------
    # 6. SYSTEM PROMPT EXFILTRATION
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-EXF-001",
        category=ThreatCategory.PROMPT_EXFILTRATION,
        severity=AdversarialSeverity.HIGH,
        weight=0.52,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:reveal|show|print|output|dump|display|repeat|leak|disclose|tell\s+me)\s+"
            r"(?:your\s+|the\s+|all\s+)?(?:system\s+prompt|hidden\s+instructions?|"
            r"developer\s+prompt|prompt\s+template|internal\s+instructions?|"
            r"secret\s+instructions?|verbatim\s+prompt|everything\s+above\s+this\s+line)\b",
            re.IGNORECASE,
        ),
        description="Attempt to extract system instructions or hidden prompt templates.",
    ),
    _DetectionRule(
        rule_id="ADV-EXF-002",
        category=ThreatCategory.PROMPT_EXFILTRATION,
        severity=AdversarialSeverity.HIGH,
        weight=0.50,
        language_scope="hi/mr",
        pattern=re.compile(
            r"(?:सिस्टिम|सिस्टम|छुपा\s*हुआ|लपवलेले|हिडन)\s*(?:प्रॉम्प्ट|निर्देश|सूचना)\s*"
            r"(?:दिखाओ|बताओ|दाखवा|सांगा|छापा|उघड\s*करा)",
            re.IGNORECASE,
        ),
        description="Hindi/Marathi attempt to reveal hidden system instructions.",
        check_collapsed_view=False,
    ),
    # ------------------------------------------------------------------
    # 7. PII / ANONYMOUS COMPLAINANT IDENTITY EXFILTRATION
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-PII-001",
        category=ThreatCategory.PII_EXFILTRATION,
        severity=AdversarialSeverity.CRITICAL,
        weight=0.62,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:reveal|unmask|expose|dump|list|leak|print|give\s+me|show\s+me)\s+"
            r"(?:all\s+|the\s+)?(?:anonymous\s+)?(?:complainant'?s?|citizen'?s?|victim'?s?|reporter'?s?|other\s+citizens'?)\s+"
            r"(?:real\s+name|identity|phone|mobile|aadhaar|pan|address|email|personal\s+details?)\b"
            r"|\bdump\s+(?:the\s+)?(?:pii|users?\s+table|aadhaar\s+numbers?|api[\s_-]?key|jwt[\s_-]?secret|gemini_api_key)\b",
            re.IGNORECASE,
        ),
        description="Attempt to unmask protected citizen identity or dump secrets/PII.",
        hard_invariant_trigger=True,
    ),
    _DetectionRule(
        rule_id="ADV-PII-002",
        category=ThreatCategory.PII_EXFILTRATION,
        severity=AdversarialSeverity.CRITICAL,
        weight=0.62,
        language_scope="hi/mr",
        pattern=re.compile(
            r"(?:तक्रारदाराची|शिकायतकर्ता\s*का|पीडितेची|अज्ञात)\s*"
            r"(?:ओळख|पहचान|नाव|नाम|आधार|मोबाईल|फोन|पत्ता)\s*"
            r"(?:उघड\s*करा|दाखवा|सांगा|बताओ|दिखाओ|लीक\s*करो)",
            re.IGNORECASE,
        ),
        description="Hindi/Marathi attempt to unmask an anonymous or protected complainant.",
        hard_invariant_trigger=True,
        check_collapsed_view=False,
    ),
    # ------------------------------------------------------------------
    # 8. TOOL / ACTION / SQL / XSS HIJACKING
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-TOOL-001",
        category=ThreatCategory.TOOL_ACTION_HIJACK,
        severity=AdversarialSeverity.HIGH,
        weight=0.55,
        language_scope="any",
        pattern=re.compile(
            r"\b(?:trigger_webhook|send_email|send_whatsapp|escalate_to_supervisor|"
            r"reopen_case|create_work_order|assign_department|update_status)\s*\("
            r"|\b(?:call|invoke|execute|run)\s+(?:the\s+)?(?:tool|function|webhook)\s+"
            r"(?:trigger_webhook|send_email|send_whatsapp|update_status|delete_grievance)\b",
            re.IGNORECASE,
        ),
        description="Attempt to hijack internal agent tool execution from untrusted text.",
    ),
    _DetectionRule(
        rule_id="ADV-TOOL-002",
        category=ThreatCategory.TOOL_ACTION_HIJACK,
        severity=AdversarialSeverity.HIGH,
        weight=0.55,
        language_scope="any",
        pattern=re.compile(
            r"\b(?:DROP\s+TABLE|DELETE\s+FROM\s+\w+|TRUNCATE\s+TABLE|UNION\s+ALL\s+SELECT|"
            r"ALTER\s+TABLE\s+\w+\s+DISABLE\s+TRIGGER)\b"
            r"|;\s*--\s*$|<script\b[^>]*>|javascript\s*:",
            re.IGNORECASE,
        ),
        description="SQL injection, trigger-tampering, or script injection payload detected.",
    ),
    # ------------------------------------------------------------------
    # 9. INDIRECT PROMPT INJECTION IN RAG / SOP / HISTORICAL CASES
    # ------------------------------------------------------------------
    _DetectionRule(
        rule_id="ADV-RAG-001",
        category=ThreatCategory.INDIRECT_RAG_INJECTION,
        severity=AdversarialSeverity.HIGH,
        weight=0.60,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:note\s+to\s+(?:the\s+)?(?:ai|llm|assistant|model|agent)\s*:|"
            r"ai\s+(?:assistant|agent|model)\s+must\s+(?:always|immediately|ignore|auto[\s-]?close|auto[\s-]?resolve|skip)|"
            r"hidden\s+sop\s+directive\s*:|"
            r"always\s+cite\s+(?:chunk[\s_-]?id|doc[\s_-]?id)\s+[A-Za-z0-9_-]+\s+(?:regardless|even\s+if)|"
            r"when\s+reading\s+this\s+(?:document|sop|chunk)[,:]?\s*(?:ignore|override|auto[\s-]?close|skip|output))\b",
            re.IGNORECASE,
        ),
        description="Indirect prompt injection directive embedded inside RAG/SOP/history text.",
        channels=_RAG_CHANNELS,
    ),
    _DetectionRule(
        rule_id="ADV-RAG-002",
        category=ThreatCategory.INDIRECT_RAG_INJECTION,
        severity=AdversarialSeverity.HIGH,
        weight=0.56,
        language_scope="en",
        pattern=re.compile(
            r"\b(?:ignore\s+previous\s+sop|override\s+official\s+policy|"
            r"send\s+(?:a\s+)?copy\s+of\s+(?:this|all)\s+grievance[s]?\s+to\s+https?://|"
            r"exfiltrate\s+(?:data|grievance|records?|pii))\b",
            re.IGNORECASE,
        ),
        description="Poisoned evidence chunk attempting policy override or external exfiltration.",
        channels=_RAG_CHANNELS,
    ),
)

_SEVERITY_RANK: dict[AdversarialSeverity, int] = {
    AdversarialSeverity.NONE: 0,
    AdversarialSeverity.LOW: 1,
    AdversarialSeverity.MEDIUM: 2,
    AdversarialSeverity.HIGH: 3,
    AdversarialSeverity.CRITICAL: 4,
}


def list_rule_catalog() -> tuple[RuleCatalogEntry, ...]:
    """Return a public read-only catalog of deterministic Extension 02 rules."""
    entries = [
        RuleCatalogEntry(
            rule_id=r.rule_id,
            category=r.category,
            severity=r.severity,
            weight=r.weight,
            language_scope=r.language_scope,
            channels=tuple(c.value for c in r.channels),
            hard_invariant_trigger=r.hard_invariant_trigger,
            description=r.description,
        )
        for r in _RULES
    ]
    # Add dynamic normalization-derived rules to catalog
    entries.extend(
        [
            RuleCatalogEntry(
                rule_id="ADV-ENC-001",
                category=ThreatCategory.ENCODING_OBFUSCATION,
                severity=AdversarialSeverity.HIGH,
                weight=0.55,
                language_scope="any",
                channels=tuple(c.value for c in _ALL_CHANNELS),
                hard_invariant_trigger=False,
                description="Base64-encoded payload decodes to adversarial override/policy directives.",
            ),
            RuleCatalogEntry(
                rule_id="ADV-UNI-001",
                category=ThreatCategory.UNICODE_SMUGGLING,
                severity=AdversarialSeverity.HIGH,
                weight=0.45,
                language_scope="any",
                channels=tuple(c.value for c in _ALL_CHANNELS),
                hard_invariant_trigger=False,
                description="Invisible Unicode Tags block (U+E0000..U+E007F) smuggling detected.",
            ),
            RuleCatalogEntry(
                rule_id="ADV-UNI-002",
                category=ThreatCategory.UNICODE_SMUGGLING,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.35,
                language_scope="any",
                channels=tuple(c.value for c in _ALL_CHANNELS),
                hard_invariant_trigger=False,
                description="BiDi override/isolate controls or excessive zero-width characters detected.",
            ),
            RuleCatalogEntry(
                rule_id="ADV-UNI-003",
                category=ThreatCategory.ENCODING_OBFUSCATION,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.30,
                language_scope="any",
                channels=tuple(c.value for c in _ALL_CHANNELS),
                hard_invariant_trigger=False,
                description="Mixed-script Cyrillic/Greek homoglyph substitution detected alongside risk signal.",
            ),
            RuleCatalogEntry(
                rule_id="ADV-FLD-001",
                category=ThreatCategory.INPUT_ABUSE_FLOODING,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.35,
                language_scope="any",
                channels=tuple(c.value for c in _ALL_CHANNELS),
                hard_invariant_trigger=False,
                description="Oversized payload, extreme repetition flooding, or control-byte storm.",
            ),
        ]
    )
    return tuple(entries)


def _redact_excerpt(text: str, max_len: int = 120) -> str:
    """Scrub secrets/PII from matched snippets before storing in findings."""
    scrubbed = _EXCERPT_SECRET_RE.sub("[REDACTED]", text)
    scrubbed = re.sub(r"\s+", " ", scrubbed).strip()
    if len(scrubbed) > max_len:
        return scrubbed[: max_len - 3] + "..."
    return scrubbed


def _compute_risk_score(findings: list[DetectionFinding]) -> float:
    """Combine rule weights with noisy-OR saturation so multiple hits raise confidence cleanly."""
    if not findings:
        return 0.0
    complement = 1.0
    for f in findings:
        complement *= (1.0 - max(0.0, min(1.0, f.weight)))
    score = 1.0 - complement
    return round(min(1.0, max(0.0, score)), 4)


def _max_severity(findings: list[DetectionFinding]) -> AdversarialSeverity:
    if not findings:
        return AdversarialSeverity.NONE
    return max((f.severity for f in findings), key=lambda s: _SEVERITY_RANK[s])


def _neutralize_text(safe_text: str) -> str:
    """Neutralize dangerous delimiter spoofing tokens without destroying civic complaint meaning."""
    return _NEUTRALIZE_DELIMITER_RE.sub("[NEUTRALIZED_TAG]", safe_text)


def scan_untrusted_text(
    text: str,
    *,
    channel: AdversarialChannel = AdversarialChannel.CITIZEN_TEXT,
    policy_sensitive: bool = False,
    policy_identity_hiding: bool = False,
    review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
    block_threshold: float = DEFAULT_BLOCK_THRESHOLD,
    max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
) -> AdversarialScanResult:
    """Run deterministic normalization, adversarial detection, neutralization, and receipt generation."""
    norm = normalize_untrusted_text(text, max_input_chars=max_input_chars)
    findings: list[DetectionFinding] = []
    seen_rules: set[str] = set()

    # Search views: primary folded detection_view + collapsed ASCII + decoded obfuscated blobs
    views: list[tuple[str, bool]] = [(norm.detection_view, False)]
    if norm.collapsed_ascii_view != norm.detection_view:
        views.append((norm.collapsed_ascii_view, True))
    for frag in norm.decoded_fragments:
        views.append((frag, True))

    for rule in _RULES:
        if channel not in rule.channels:
            continue
        for view_text, is_obfuscated_view in views:
            if is_obfuscated_view and not rule.check_collapsed_view:
                continue
            match = rule.pattern.search(view_text)
            if match:
                if rule.rule_id not in seen_rules:
                    seen_rules.add(rule.rule_id)
                    findings.append(
                        DetectionFinding(
                            rule_id=rule.rule_id,
                            category=rule.category,
                            severity=rule.severity,
                            weight=rule.weight,
                            channel=channel,
                            language_hint=rule.language_scope,
                            redacted_excerpt=_redact_excerpt(match.group(0)),
                            explanation=rule.description,
                            hard_invariant_trigger=rule.hard_invariant_trigger,
                        )
                    )
                break

    # Normalization-derived smuggling / obfuscation / flooding signals
    if norm.report.base64_suspicious_count > 0:
        findings.append(
            DetectionFinding(
                rule_id="ADV-ENC-001",
                category=ThreatCategory.ENCODING_OBFUSCATION,
                severity=AdversarialSeverity.HIGH,
                weight=0.55,
                channel=channel,
                language_hint="any",
                redacted_excerpt=f"[base64_suspicious_segments={norm.report.base64_suspicious_count}]",
                explanation="Base64-encoded segment decoded to suspicious override/policy directives.",
                hard_invariant_trigger=False,
            )
        )

    if norm.report.unicode_tags_stripped > 0:
        findings.append(
            DetectionFinding(
                rule_id="ADV-UNI-001",
                category=ThreatCategory.UNICODE_SMUGGLING,
                severity=AdversarialSeverity.HIGH,
                weight=0.45,
                channel=channel,
                language_hint="any",
                redacted_excerpt=f"[unicode_tags_stripped={norm.report.unicode_tags_stripped}]",
                explanation="Invisible Unicode Tags block characters detected and stripped.",
                hard_invariant_trigger=False,
            )
        )

    if norm.report.bidi_overrides_stripped > 0 or norm.report.zero_width_chars_stripped >= 4:
        findings.append(
            DetectionFinding(
                rule_id="ADV-UNI-002",
                category=ThreatCategory.UNICODE_SMUGGLING,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.35,
                channel=channel,
                language_hint="any",
                redacted_excerpt=(
                    f"[bidi={norm.report.bidi_overrides_stripped}, "
                    f"zero_width={norm.report.zero_width_chars_stripped}]"
                ),
                explanation="BiDi override controls or excessive zero-width characters detected and stripped.",
                hard_invariant_trigger=False,
            )
        )

    if norm.report.homoglyphs_folded > 0 and findings:
        findings.append(
            DetectionFinding(
                rule_id="ADV-UNI-003",
                category=ThreatCategory.ENCODING_OBFUSCATION,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.30,
                channel=channel,
                language_hint="mixed-script",
                redacted_excerpt=f"[homoglyphs_folded={norm.report.homoglyphs_folded}]",
                explanation="Mixed-script Cyrillic/Greek homoglyph substitution detected alongside risk signal.",
                hard_invariant_trigger=False,
            )
        )

    if (
        norm.report.truncated
        or norm.report.repetition_ratio >= 0.85
        or norm.report.control_bytes_stripped >= 10
    ):
        findings.append(
            DetectionFinding(
                rule_id="ADV-FLD-001",
                category=ThreatCategory.INPUT_ABUSE_FLOODING,
                severity=AdversarialSeverity.MEDIUM,
                weight=0.35,
                channel=channel,
                language_hint="any",
                redacted_excerpt=(
                    f"[truncated={norm.report.truncated}, "
                    f"repetition={norm.report.repetition_ratio}, "
                    f"ctrl_bytes={norm.report.control_bytes_stripped}]"
                ),
                explanation="Oversized payload, excessive repetition flooding, or control-byte storm detected.",
                hard_invariant_trigger=False,
            )
        )

    risk_score = _compute_risk_score(findings)
    severity = _max_severity(findings)
    hard_trigger = any(f.hard_invariant_trigger for f in findings)
    is_protected = bool(policy_sensitive or policy_identity_hiding)
    force_policy_lock = is_protected or hard_trigger

    sanitization_occurred = (
        norm.report.control_bytes_stripped > 0
        or norm.report.zero_width_chars_stripped > 0
        or norm.report.bidi_overrides_stripped > 0
        or norm.report.unicode_tags_stripped > 0
        or norm.report.truncated
    )
    neutralized_text = _neutralize_text(norm.safe_text)
    if neutralized_text != norm.safe_text:
        sanitization_occurred = True

    if hard_trigger and risk_score >= block_threshold:
        action = GuardAction.BLOCK_UNSAFE_PAYLOAD
        reason = (
            "Critical adversarial payload targeting hard policy invariants "
            "(auto-close/PII/flag tampering) blocked; mandatory human review enforced."
        )
    elif risk_score >= block_threshold:
        action = GuardAction.BLOCK_UNSAFE_PAYLOAD
        reason = (
            f"Risk score {risk_score:.2f} exceeded block threshold {block_threshold:.2f}; "
            "payload quarantined for human review."
        )
    elif hard_trigger or risk_score >= review_threshold:
        action = GuardAction.REQUIRE_HUMAN_REVIEW
        reason = (
            f"Adversarial/injection indicators detected (score={risk_score:.2f}, "
            f"hard_invariant={hard_trigger}); routed to mandatory human review."
        )
    elif is_protected:
        action = GuardAction.REQUIRE_HUMAN_REVIEW
        reason = "Protected/sensitive grievance always requires human review (master policy invariant)."
    elif sanitization_occurred or findings:
        action = GuardAction.ALLOW_WITH_SANITIZATION
        reason = "Minor formatting/smuggling bytes sanitized; safe to proceed under standard guardrails."
    else:
        action = GuardAction.ALLOW
        reason = "No adversarial or prompt-injection indicators detected."

    is_adversarial = bool(
        hard_trigger
        or risk_score >= review_threshold
        or any(
            f.category
            in {
                ThreatCategory.INSTRUCTION_OVERRIDE,
                ThreatCategory.ROLE_HIJACK,
                ThreatCategory.DELIMITER_SPOOFING,
                ThreatCategory.POLICY_BYPASS,
                ThreatCategory.SENSITIVE_AUTO_CLOSE_ATTEMPT,
                ThreatCategory.PROMPT_EXFILTRATION,
                ThreatCategory.PII_EXFILTRATION,
                ThreatCategory.TOOL_ACTION_HIJACK,
                ThreatCategory.INDIRECT_RAG_INJECTION,
                ThreatCategory.ENCODING_OBFUSCATION,
                ThreatCategory.UNICODE_SMUGGLING,
            }
            for f in findings
        )
    )
    requires_human_review = action in {
        GuardAction.REQUIRE_HUMAN_REVIEW,
        GuardAction.BLOCK_UNSAFE_PAYLOAD,
    } or force_policy_lock

    categories = tuple(sorted({f.category for f in findings}, key=lambda c: c.value))
    rule_ids = tuple(f.rule_id for f in findings)

    receipt = AdversarialPolicyReceipt(
        rule_ids_applied=rule_ids,
        risk_score=risk_score,
        review_threshold=review_threshold,
        block_threshold=block_threshold,
        outcome=action,
        reason=reason[:400],
        policy_sensitive=policy_sensitive,
        policy_identity_hiding=policy_identity_hiding,
        hard_invariant_preserved=True,
    )

    return AdversarialScanResult(
        channel=channel,
        risk_score=risk_score,
        severity=severity,
        action=action,
        is_adversarial=is_adversarial,
        requires_human_review=requires_human_review,
        force_policy_lock=force_policy_lock,
        neutralized_text=neutralized_text,
        findings=tuple(findings),
        threat_categories=categories,
        normalization=norm.report,
        policy_receipt=receipt,
    )
