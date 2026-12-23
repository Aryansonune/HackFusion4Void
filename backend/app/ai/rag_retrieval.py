"""Honest pgvector availability check, keyword retrieval, RRF fusion, and conflict checks."""

from collections.abc import Sequence
import importlib.util
import re
from typing import Literal

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.ai.rag_contracts import RetrievalMode, RetrievedChunkEvidence
from app.ai.rag_ingestion import DEFAULT_CHUNK_SIZE_CHARS
from app.models.knowledge import (
    KnowledgeAccessScope,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentStatus,
)
from app.models.user import User, UserRole

_WORD_RE = re.compile(r"[a-z0-9\u0900-\u097f]{2,}", re.IGNORECASE)
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "can", "will", "should", "what", "when",
        "where", "which", "who", "how", "about", "into", "over", "under", "your",
        "our", "their", "been", "does", "did", "all", "any",
    }
)


def is_pgvector_python_installed() -> bool:
    return importlib.util.find_spec("pgvector") is not None


def detect_pgvector_status(db: Session) -> tuple[bool, bool, bool, RetrievalMode]:
    """Return (python_pkg_installed, server_ext_available, db_ext_enabled, retrieval_mode).

    Never fakes semantic/vector availability when pgvector is absent.
    """
    py_installed = is_pgvector_python_installed()
    dialect = db.get_bind().dialect.name
    if dialect != "postgresql":
        return py_installed, False, False, "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"

    ext_available = False
    ext_enabled = False
    try:
        row = db.execute(
            text(
                "SELECT default_version, installed_version "
                "FROM pg_available_extensions WHERE name = 'vector'"
            )
        ).first()
        if row is not None:
            ext_available = True
            ext_enabled = row[1] is not None
    except Exception:
        ext_available = False
        ext_enabled = False

    # Dense vector storage, embedding generation, and similarity queries are not yet
    # implemented; never report HYBRID_PGVECTOR merely because the extension is present.
    return py_installed, ext_available, ext_enabled, "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"


def tokenize_query(query_text: str) -> list[str]:
    return [
        tok.lower()
        for tok in _WORD_RE.findall(query_text)
        if tok.lower() not in _STOPWORDS
    ]


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]],
    *,
    k: int = 60,
) -> list[tuple[str, float]]:
    """Deterministic Reciprocal Rank Fusion over one or more ordered ID rankings."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        seen_in_list: set[str] = set()
        for rank_idx, item_id in enumerate(ranked, start=1):
            if item_id in seen_in_list:
                continue
            seen_in_list.add(item_id)
            scores[item_id] = scores.get(item_id, 0.0) + (1.0 / (k + rank_idx))
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def _lexical_score(query_tokens: list[str], *, title: str, chunk_text: str) -> float:
    if not query_tokens:
        return 0.0
    title_tokens = set(tokenize_query(title))
    body_tokens = tokenize_query(chunk_text)
    body_set = set(body_tokens)
    if not body_set and not title_tokens:
        return 0.0

    unique_q = set(query_tokens)
    hits = 0.0
    for tok in unique_q:
        if tok in body_set:
            # Slight TF bonus bounded cleanly
            tf = body_tokens.count(tok)
            hits += 1.0 + min(0.5, 0.1 * max(0, tf - 1))
        if tok in title_tokens:
            hits += 0.35
    max_possible = len(unique_q) * 1.85
    return round(min(1.0, hits / max_possible), 4)


def _apply_rbac_scope_filter(stmt, *, user: User):
    if user.role == UserRole.ADMIN.value:
        return stmt
    if user.role == UserRole.OFFICER.value:
        if user.department_id:
            return stmt.where(
                or_(
                    KnowledgeDocument.access_scope == KnowledgeAccessScope.PUBLIC_CITIZEN.value,
                    KnowledgeDocument.access_scope == KnowledgeAccessScope.OFFICER_ALL.value,
                    (
                        (KnowledgeDocument.access_scope == KnowledgeAccessScope.OFFICER_DEPARTMENT.value)
                        & (KnowledgeDocument.department_id == user.department_id)
                    ),
                )
            )
        return stmt.where(
            or_(
                KnowledgeDocument.access_scope == KnowledgeAccessScope.PUBLIC_CITIZEN.value,
                KnowledgeDocument.access_scope == KnowledgeAccessScope.OFFICER_ALL.value,
            )
        )
    # Citizens cannot access internal documents via officer KB search
    return stmt.where(KnowledgeDocument.access_scope == KnowledgeAccessScope.PUBLIC_CITIZEN.value)


def retrieve_knowledge_chunks(
    db: Session,
    *,
    user: User,
    query_text: str,
    department_id: str | None = None,
    category_id: str | None = None,
    include_superseded: bool = False,
    top_k: int = 5,
    min_relevance_score: float = 0.15,
) -> tuple[list[RetrievedChunkEvidence], RetrievalMode, bool, bool]:
    """Retrieve RBAC-scoped policy chunks cleanly using keyword retrieval (honest pgvector flag).

    Returns ``(hits, retrieval_mode, insufficient_evidence, conflicting_evidence)``.
    """
    _py_ok, _srv_ok, _db_ok, mode = detect_pgvector_status(db)
    effective_mode: RetrievalMode = "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE" if mode != "HYBRID_PGVECTOR" else "HYBRID_PGVECTOR"
    dialect = db.get_bind().dialect.name

    stmt = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.document_id)
    )
    stmt = _apply_rbac_scope_filter(stmt, user=user)

    if include_superseded and user.role == UserRole.ADMIN.value:
        stmt = stmt.where(
            KnowledgeDocument.status.in_(
                [KnowledgeDocumentStatus.ACTIVE.value, KnowledgeDocumentStatus.SUPERSEDED.value]
            )
        )
    else:
        stmt = stmt.where(KnowledgeDocument.status == KnowledgeDocumentStatus.ACTIVE.value)

    if department_id:
        stmt = stmt.where(KnowledgeDocument.department_id == department_id)
    if category_id:
        stmt = stmt.where(KnowledgeDocument.category_id == category_id)

    query_tokens = tokenize_query(query_text)
    if not query_tokens:
        return [], effective_mode, True, False

    scored: list[tuple[float, KnowledgeChunk, KnowledgeDocument, Literal["KEYWORD_FTS", "KEYWORD_LEXICAL"]]] = []

    if dialect == "postgresql":
        # Use native PostgreSQL full-text ranking without pre-loading all chunks into memory.
        ts_query = func.plainto_tsquery("english", query_text)
        ts_vector = func.to_tsvector("english", KnowledgeChunk.chunk_text)
        rank_expr = func.ts_rank_cd(ts_vector, ts_query)
        fts_stmt = (
            stmt.add_columns(rank_expr.label("rank"))
            .where(ts_vector.op("@@")(ts_query))
            .order_by(rank_expr.desc(), KnowledgeChunk.chunk_id.asc())
            .limit(max(1, top_k * 2))
        )
        fts_rows = list(db.execute(fts_stmt).all())
        for chunk, doc, rank in fts_rows:
            norm_rank = round(min(1.0, float(rank or 0.0)), 4)
            scored.append((norm_rank, chunk, doc, "KEYWORD_FTS"))
    else:
        rows = list(db.execute(stmt).all())
        if not rows:
            return [], effective_mode, True, False
        for chunk, doc in rows:
            s = _lexical_score(query_tokens, title=doc.title, chunk_text=chunk.chunk_text)
            if s > 0.0:
                scored.append((s, chunk, doc, "KEYWORD_LEXICAL"))

    scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
    top_scored = [item for item in scored if item[0] >= min_relevance_score][: max(1, top_k)]

    hits: list[RetrievedChunkEvidence] = [
        RetrievedChunkEvidence(
            chunk_id=chunk.chunk_id,
            document_id=doc.document_id,
            source_key=doc.source_key,
            title=doc.title,
            version=doc.version,
            status=doc.status,
            department_id=doc.department_id,
            category_id=doc.category_id,
            source_origin=doc.source_origin,
            is_synthetic=doc.is_synthetic,
            access_scope=doc.access_scope,
            excerpt=chunk.chunk_text[:DEFAULT_CHUNK_SIZE_CHARS],
            score=score,
            retrieval_source=src_label,
        )
        for score, chunk, doc, src_label in top_scored
    ]

    insufficient_evidence = len(hits) == 0 or hits[0].score < min_relevance_score

    # Detect potential conflicting/outdated evidence (multiple versions/statuses for same source_key)
    versions_by_key: dict[str, set[int]] = {}
    for hit in hits:
        versions_by_key.setdefault(hit.source_key, set()).add(hit.version)
    conflicting_evidence = any(len(vers) > 1 for vers in versions_by_key.values())

    return hits, effective_mode, insufficient_evidence, conflicting_evidence
