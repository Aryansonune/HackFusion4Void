"""Database-independent loader for ingesting Markdown SOP files into KnowledgeDocument/KnowledgeChunk."""

from datetime import date
from pathlib import Path
import re
from typing import Any

from sqlalchemy.orm import Session

from app.ai.embedding_service import EmbeddingError, EmbeddingService
from app.models.knowledge import KnowledgeAccessScope, KnowledgeSourceOrigin
from app.models.user import User
from app.schemas.knowledge import KnowledgeDocumentIngestRequest
from app.services.rag_service import ingest_knowledge_document

_TITLE_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_META_RE = re.compile(r"^-\s+\*\*(.+?):\*\*\s+`([^`]+)`", re.MULTILINE)


class _OfflineNoOpEmbeddingService(EmbeddingService):
    """Explicit offline stub for SQLite ingestion without external Gemini calls."""

    def embed_texts(self, texts: list[str], *, task_type: str = "RETRIEVAL_DOCUMENT", title: str | None = None) -> list[list[float]]:
        raise EmbeddingError("SQLite offline ingestion skips live embeddings.")

    def embed_query(self, query_text: str) -> list[float]:
        raise EmbeddingError("SQLite offline mode skips live query embeddings.")


def parse_markdown_sop(path: Path) -> KnowledgeDocumentIngestRequest:
    """Parse a structured synthetic Markdown SOP file into a KnowledgeDocumentIngestRequest."""
    raw = path.read_text(encoding="utf-8")
    title_match = _TITLE_RE.search(raw)
    title = title_match.group(1).strip() if title_match else path.stem.replace("_", " ").title()

    meta: dict[str, str] = {}
    for key, val in _META_RE.findall(raw):
        meta[key.strip().lower()] = val.strip()

    source_key = meta.get("source key") or path.stem.replace("_", "-")
    version = int(meta.get("version", "1"))
    dept_id = meta.get("department")
    if dept_id and not re.match(r"^D\d{3}$", dept_id):
        dept_id = None
    cat_id = meta.get("category")
    if cat_id and not re.match(r"^C\d{3}$", cat_id):
        cat_id = None

    scope_str = meta.get("access scope", KnowledgeAccessScope.OFFICER_ALL.value)
    access_scope = KnowledgeAccessScope(scope_str)

    eff_raw = meta.get("effective date")
    effective_date = date.fromisoformat(eff_raw) if eff_raw else None

    origin_raw = meta.get("origin", KnowledgeSourceOrigin.SYNTHETIC_DEMO.value)
    source_origin = KnowledgeSourceOrigin(origin_raw)

    return KnowledgeDocumentIngestRequest(
        source_key=source_key,
        version=version,
        title=title,
        department_id=dept_id,
        category_id=cat_id,
        source_origin=source_origin,
        is_synthetic=True,
        access_scope=access_scope,
        effective_date=effective_date,
        expiry_date=None,
        content_format="text/markdown",
        content_text=raw,
    )


def ingest_knowledge_docs_dir(
    db: Session,
    *,
    acting_admin: User,
    docs_dir: Path,
    embedding_service: EmbeddingService | None = None,
) -> dict[str, Any]:
    """Idempotently ingest all Markdown SOP files (excluding README.md) using ingest_knowledge_document()."""
    if not docs_dir.exists():
        return {"files": 0, "ingested": 0, "skipped": 0, "chunks_created": 0}

    dialect = db.get_bind().dialect.name
    resolved_emb = embedding_service
    if resolved_emb is None and dialect != "postgresql":
        resolved_emb = _OfflineNoOpEmbeddingService()

    md_files = sorted(p for p in docs_dir.glob("*.md") if p.name.lower() != "readme.md")
    ingested = 0
    skipped = 0
    chunks_created = 0

    for md_path in md_files:
        payload = parse_markdown_sop(md_path)
        _doc, was_skipped, n_chunks = ingest_knowledge_document(
            db,
            acting_admin=acting_admin,
            payload=payload,
            embedding_service=resolved_emb,
        )
        if was_skipped:
            skipped += 1
        else:
            ingested += 1
            chunks_created += n_chunks

    return {
        "files": len(md_files),
        "ingested": ingested,
        "skipped": skipped,
        "chunks_created": chunks_created,
    }
