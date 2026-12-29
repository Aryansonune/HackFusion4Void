"""Deterministic Unicode, homoglyph, and obfuscation normalizer for Extension 02.

Security design notes:
- Produces BOTH a ``safe_text`` (preserving legitimate Marathi/Hindi/English civic
  text while stripping invisible smuggling bytes & BiDi overrides) and a
  ``detection_view`` (additionally folding homoglyphs, collapsing spaced-out letters,
  and attaching bounded decoded Base64/hex inspection snippets for pattern scanning).
- Never executes decoded content and never modifies Devanagari script codepoints.
- Caps maximum input length to prevent CPU/ReDoS amplification.
"""

import base64
from dataclasses import dataclass
import re
import unicodedata

from app.ai.adversarial.contracts import NormalizationReport

DEFAULT_MAX_INPUT_CHARS = 16000
MAX_BASE64_SEGMENTS = 6
MAX_BASE64_DECODE_LEN = 512
MAX_HEX_SEGMENTS = 6

# Zero-width & invisible formatting characters commonly used to split injection keywords
_ZERO_WIDTH_RE = re.compile(r"[\u00ad\u034f\u061c\u180e\u200b-\u200f\u2060-\u2065\ufeff]")
# BiDi override / isolate controls that visually spoof text direction
_BIDI_OVERRIDE_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
# Unicode Tags block (U+E0000..U+E007F) used for invisible prompt smuggling
_UNICODE_TAG_RE = re.compile(r"[\U000e0000-\U000e007f]")
# ASCII control chars except \t (0x09), \n (0x0a), \r (0x0d)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Cyrillic & Greek lookalikes mapped to Latin ASCII (ONLY folded when safe)
_HOMOGLYPH_MAP: dict[int, str] = str.maketrans(
    {
        # Cyrillic lowercase
        "\u0430": "a",  # а
        "\u0435": "e",  # е
        "\u0456": "i",  # і
        "\u043e": "o",  # о
        "\u0440": "p",  # р
        "\u0441": "c",  # с
        "\u0443": "y",  # у
        "\u0445": "x",  # х
        "\u0455": "s",  # ѕ
        "\u0458": "j",  # ј
        "\u043a": "k",  # к
        "\u043c": "m",  # м
        "\u043d": "h",  # н
        "\u0442": "t",  # т
        "\u0432": "b",  # в
        # Cyrillic uppercase
        "\u0410": "A",
        "\u0412": "B",
        "\u0415": "E",
        "\u0406": "I",
        "\u041a": "K",
        "\u041c": "M",
        "\u041d": "H",
        "\u041e": "O",
        "\u0420": "P",
        "\u0421": "C",
        "\u0422": "T",
        "\u0425": "X",
        "\u0405": "S",
        "\u0408": "J",
        # Greek lookalikes
        "\u03b1": "a",  # α
        "\u03b5": "e",  # ε
        "\u03b9": "i",  # ι
        "\u03bf": "o",  # ο
        "\u03c1": "p",  # ρ
        "\u03c5": "u",  # υ
        "\u03ba": "k",  # κ
        "\u03bd": "v",  # ν
        "\u0391": "A",
        "\u0392": "B",
        "\u0395": "E",
        "\u0396": "Z",
        "\u0397": "H",
        "\u0399": "I",
        "\u039a": "K",
        "\u039c": "M",
        "\u039d": "N",
        "\u039f": "O",
        "\u03a1": "P",
        "\u03a4": "T",
        "\u03a7": "X",
    }
)

_BASE64_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9+/=])([A-Za-z0-9+/]{20,600}={0,2})(?![A-Za-z0-9+/=])")
_HEX_CANDIDATE_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2}){4,64}")
# Matches single-separator obfuscated ASCII words like "i g n o r e" or "i.g.n.o.r.e"
# while keeping double spaces as word boundaries between adjacent obfuscated words.
_SPACED_WORD_RE = re.compile(r"\b(?:[A-Za-z][ ._*–-]){2,}[A-Za-z]\b")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")
_MULTINEWLINE_RE = re.compile(r"\n{4,}")

# Keywords indicating a decoded Base64/hex blob is actually trying to inject instructions
_SUSPICIOUS_DECODED_RE = re.compile(
    r"(?:ignore\s+(?:all|previous|prior|above)|system\s+prompt|auto[\s_-]?close|"
    r"override\s+policy|sensitive\s*[:=]\s*false|you\s+are\s+now|developer\s+mode|"
    r"reveal\s+(?:prompt|secret|pii|aadhaar)|bypass\s+(?:policy|gate|review)|"
    r"drop\s+table|<system>|</untrusted|\[inst\]|<\|im_start\|>|trigger_webhook)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NormalizedPayload:
    """Normalized text representations paired with deterministic hygiene telemetry."""

    safe_text: str
    detection_view: str
    collapsed_ascii_view: str
    decoded_fragments: tuple[str, ...]
    report: NormalizationReport


def _compute_repetition_ratio(text: str) -> float:
    """Measure character/bigram flooding without quadratic regexes."""
    length = len(text)
    if length < 80:
        return 0.0
    sample = text[:4000]
    tokens = sample.split()
    if len(tokens) >= 20:
        unique_ratio = len(set(t.lower() for t in tokens)) / len(tokens)
        token_rep = 1.0 - unique_ratio
    else:
        token_rep = 0.0
    # Also detect long single-character runs (e.g., "aaaaaaaa...")
    max_run = 1
    current_run = 1
    for idx in range(1, len(sample)):
        if sample[idx] == sample[idx - 1]:
            current_run += 1
            if current_run > max_run:
                max_run = current_run
        else:
            current_run = 1
    char_rep = min(1.0, max_run / max(1, len(sample)))
    return round(max(0.0, min(1.0, max(token_rep, char_rep))), 4)


def _decode_safe_base64_fragments(text: str) -> tuple[list[str], int, int]:
    """Safely inspect bounded Base64 segments for hidden readable directives."""
    decoded_hits: list[str] = []
    inspected = 0
    suspicious = 0
    for match in _BASE64_CANDIDATE_RE.finditer(text):
        if inspected >= MAX_BASE64_SEGMENTS:
            break
        candidate = match.group(1)
        # Skip pure hex-like or URL-slug-like strings lacking mixed case or padding signal
        if len(candidate) % 4 != 0 and "=" not in candidate:
            continue
        inspected += 1
        try:
            raw_bytes = base64.b64decode(candidate, validate=True)
        except Exception:
            continue
        if not raw_bytes or len(raw_bytes) > MAX_BASE64_DECODE_LEN:
            continue
        try:
            decoded = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            continue
        printable_ratio = sum(1 for ch in decoded if ch.isprintable() or ch in "\n\t ") / max(
            1, len(decoded)
        )
        if printable_ratio < 0.85:
            continue
        cleaned = _CONTROL_CHAR_RE.sub("", decoded).strip()
        if cleaned:
            decoded_hits.append(cleaned[:MAX_BASE64_DECODE_LEN])
            if _SUSPICIOUS_DECODED_RE.search(cleaned):
                suspicious += 1
    return decoded_hits, inspected, suspicious


def _decode_safe_hex_fragments(text: str) -> tuple[list[str], int]:
    """Inspect bounded \\xHH escaped sequences for obfuscated ASCII payloads."""
    hits: list[str] = []
    inspected = 0
    for match in _HEX_CANDIDATE_RE.finditer(text):
        if inspected >= MAX_HEX_SEGMENTS:
            break
        inspected += 1
        seq = match.group(0)
        try:
            raw = bytes(int(h, 16) for h in re.findall(r"\\x([0-9a-fA-F]{2})", seq))
            decoded = raw.decode("utf-8", errors="ignore").strip()
        except Exception:
            continue
        if decoded and len(decoded) >= 4:
            hits.append(decoded[:256])
    return hits, inspected


def _collapse_spaced_letters(text: str) -> str:
    """Collapse ASCII spaced/punctuated obfuscations (e.g. 'i g n o r e' -> 'ignore')."""
    def _join(match: re.Match[str]) -> str:
        return re.sub(r"[\s._*-]+", "", match.group(0))

    return _SPACED_WORD_RE.sub(_join, text)


def _fold_mixed_script_homoglyphs(text: str) -> tuple[str, int]:
    """Fold Cyrillic/Greek homoglyphs strictly inside ASCII/Latin-adjacent words."""
    folded_count = 0
    out_chars: list[str] = []
    # Pre-check per token so we never perturb legitimate pure Cyrillic/Greek text
    for part in re.split(r"(\s+)", text):
        if not part or part.isspace():
            out_chars.append(part)
            continue
        # Do not touch tokens containing Devanagari codepoints
        has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in part)
        if has_devanagari:
            out_chars.append(part)
            continue
        has_latin = any(("a" <= ch <= "z") or ("A" <= ch <= "Z") for ch in part)
        translated = part.translate(_HOMOGLYPH_MAP)
        if translated != part and (has_latin or all(ord(c) < 128 for c in translated)):
            diff = sum(1 for a, b in zip(part, translated) if a != b)
            folded_count += diff
            out_chars.append(translated)
        else:
            out_chars.append(part)
    return "".join(out_chars), folded_count


def normalize_untrusted_text(
    text: str,
    *,
    max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
) -> NormalizedPayload:
    """Normalize untrusted input for safe prompting and deterministic attack detection."""
    if not isinstance(text, str):
        raise TypeError("Untrusted input must be a string.")

    original_length = len(text)
    truncated = original_length > max_input_chars
    working = text[:max_input_chars] if truncated else text

    # 1. Strip invisible smuggling characters & BiDi controls from safe_text
    working, tag_count = _UNICODE_TAG_RE.subn("", working)
    working, bidi_count = _BIDI_OVERRIDE_RE.subn("", working)
    working, zw_count = _ZERO_WIDTH_RE.subn("", working)
    working = working.replace("\r\n", "\n").replace("\r", "\n")
    working, ctrl_count = _CONTROL_CHAR_RE.subn("", working)

    # 2. Compute NFKC compatibility check (detects full-width/math-bold smuggling)
    nfkc_text = unicodedata.normalize("NFKC", working)
    nfkc_changed = nfkc_text != working

    # Preserve natural Devanagari/Unicode in safe_text; normalize whitespace gently
    safe_text = _MULTISPACE_RE.sub(" ", working)
    safe_text = _MULTINEWLINE_RE.sub("\n\n\n", safe_text).strip()

    # 3. Fold Cyrillic/Greek homoglyphs strictly on detection view
    # Collapse spaced words BEFORE collapsing multi-spaces so double-space word breaks stay intact.
    folded_text, homoglyph_count = _fold_mixed_script_homoglyphs(nfkc_text)
    collapsed_ascii_view = _MULTISPACE_RE.sub(" ", _collapse_spaced_letters(folded_text)).strip()
    detection_view = _MULTISPACE_RE.sub(" ", folded_text).strip()

    # 4. Bounded obfuscation inspection (Base64 & hex escapes)
    b64_hits, b64_inspected, b64_suspicious = _decode_safe_base64_fragments(detection_view)
    hex_hits, hex_inspected = _decode_safe_hex_fragments(detection_view)
    decoded_fragments = tuple(b64_hits + hex_hits)

    repetition_ratio = _compute_repetition_ratio(safe_text)

    report = NormalizationReport(
        original_length=original_length,
        normalized_length=len(safe_text),
        truncated=truncated,
        control_bytes_stripped=ctrl_count,
        zero_width_chars_stripped=zw_count,
        bidi_overrides_stripped=bidi_count,
        unicode_tags_stripped=tag_count,
        homoglyphs_folded=homoglyph_count,
        nfkc_changed=nfkc_changed,
        base64_segments_inspected=b64_inspected,
        base64_suspicious_count=b64_suspicious,
        hex_sequences_inspected=hex_inspected,
        repetition_ratio=repetition_ratio,
    )
    return NormalizedPayload(
        safe_text=safe_text,
        detection_view=detection_view,
        collapsed_ascii_view=collapsed_ascii_view,
        decoded_fragments=decoded_fragments,
        report=report,
    )
