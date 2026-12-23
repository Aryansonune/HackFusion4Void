"""Safe text validation, normalization, SHA-256 checksumming, and chunking for Phase 4.4 KB."""

from dataclasses import dataclass
import hashlib
import re
import unicodedata

MAX_KB_CONTENT_BYTES = 200_000
DEFAULT_CHUNK_SIZE_CHARS = 600
DEFAULT_CHUNK_OVERLAP_CHARS = 100
SUPPORTED_KB_FORMATS: frozenset[str] = frozenset({"text/plain", "text/markdown"})

_CONTROL_BYTES_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_SOURCE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,126}$")


@dataclass(frozen=True)
class PreparedChunk:
    """Deterministic, citable chunk ready for persistence."""

    chunk_id: str
    chunk_index: int
    chunk_text: str
    content_sha256: str
    token_count: int


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_source_key(source_key: str) -> str:
    cleaned = source_key.strip().lower()
    if not _SOURCE_KEY_RE.match(cleaned):
        raise ValueError(
            "source_key must be 2..127 chars of lowercase letters, digits, hyphens, or underscores."
        )
    return cleaned


def validate_content_format(content_format: str) -> str:
    cleaned = content_format.strip().lower()
    if cleaned not in SUPPORTED_KB_FORMATS:
        raise ValueError(
            f"Unsupported knowledge document format '{cleaned}'. Allowed: text/plain, text/markdown."
        )
    return cleaned


def normalize_document_text(raw_text: str) -> str:
    """Strip unsafe control bytes, reject oversized payloads, and normalize Unicode/line endings."""
    nfc_text = unicodedata.normalize("NFC", raw_text)
    encoded = nfc_text.encode("utf-8")
    if len(encoded) > MAX_KB_CONTENT_BYTES:
        raise ValueError(
            f"Document exceeds maximum allowed size of {MAX_KB_CONTENT_BYTES} bytes."
        )
    cleaned = _CONTROL_BYTES_RE.sub("", nfc_text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    normalized = _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(lines)).strip()
    if len(normalized) < 20:
        raise ValueError("Document content must be at least 20 characters after normalization.")
    return normalized


def build_stable_chunk_id(source_key: str, version: int, chunk_index: int, content_sha256: str) -> str:
    """Build deterministic, collision-resistant chunk ID bounded to <= 64 chars."""
    key_hash = sha256_text(source_key)[:8]
    prefix = f"{source_key[:20]}-{key_hash}-v{version}-c{chunk_index}"
    digest_short = content_sha256[:12]
    return f"{prefix}-{digest_short}"[:64]


def chunk_document_text(
    normalized_text: str,
    *,
    source_key: str,
    version: int,
    chunk_size_chars: int = DEFAULT_CHUNK_SIZE_CHARS,
    chunk_overlap_chars: int = DEFAULT_CHUNK_OVERLAP_CHARS,
) -> list[PreparedChunk]:
    """Split normalized text into deterministic overlapping chunks preserving sentence boundaries."""
    if chunk_size_chars < 100:
        raise ValueError("chunk_size_chars must be >= 100.")
    if chunk_overlap_chars < 0 or chunk_overlap_chars >= chunk_size_chars:
        raise ValueError("chunk_overlap_chars must be >= 0 and < chunk_size_chars.")

    chunks: list[PreparedChunk] = []
    start = 0
    idx = 0
    text_len = len(normalized_text)

    while start < text_len:
        end = min(start + chunk_size_chars, text_len)
        if end < text_len:
            # Prefer snapping back to a paragraph or sentence/word boundary
            boundary = normalized_text.rfind("\n\n", start + chunk_size_chars // 2, end)
            if boundary == -1:
                boundary = normalized_text.rfind(". ", start + chunk_size_chars // 2, end)
                if boundary != -1:
                    boundary += 1
            if boundary == -1:
                boundary = normalized_text.rfind(" ", start + chunk_size_chars // 2, end)
            if boundary != -1:
                end = boundary

        piece = normalized_text[start:end].strip()
        if piece:
            digest = sha256_text(piece)
            chunks.append(
                PreparedChunk(
                    chunk_id=build_stable_chunk_id(source_key, version, idx, digest),
                    chunk_index=idx,
                    chunk_text=piece,
                    content_sha256=digest,
                    token_count=max(1, len(piece.split())),
                )
            )
            idx += 1

        if end >= text_len:
            break
        next_start = max(start + 1, end - chunk_overlap_chars)
        start = next_start

    return chunks
