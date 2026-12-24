"""Tests for Phase 4.8 pgvector embeddings, mock service, migration 0012, and hybrid RAG."""

from pathlib import Path

from alembic import command
import pytest
from sqlalchemy import inspect, select

from app.ai.embedding_service import (
    EmbeddingDimensionError,
    EmbeddingError,
    EmbeddingService,
    MockEmbeddingService,
    _validate_vector,
    get_embedding_service,
)
from app.ai.rag_retrieval import detect_pgvector_status, retrieve_knowledge_chunks
from app.config import Settings
from app.db.session import create_db_engine
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeEmbeddingStatus
from app.models.user import User, UserRole
from app.schemas.knowledge import (
    KnowledgeAccessScope,
    KnowledgeDocumentIngestRequest,
    KnowledgeSourceOrigin,
)
from app.services.embedding_backfill_service import backfill_pending_embeddings
from app.services.rag_service import ingest_knowledge_document
from tests.test_phase4_rag import _build_alembic_cfg, _seed_rag_users, rag_env  # noqa: F401


class _FailingEmbeddingService(EmbeddingService):
    """Simulated quota/API failure embedding provider for offline tests."""

    provider_name = "gemini"
    model_name = "gemini-embedding-001"

    def embed_texts(self, texts, *, task_type="RETRIEVAL_DOCUMENT", title=None):
        raise EmbeddingError("Simulated 429 quota exhaustion")

    def embed_query(self, query):
        raise EmbeddingError("Simulated 429 quota exhaustion")


def test_embedding_column_exposes_pgvector_cosine_distance_comparator() -> None:
    """Regression test: EmbeddingVectorType must preserve Vector.comparator_factory."""
    assert hasattr(KnowledgeChunk.embedding, "cosine_distance")


def test_mock_embedding_service_dimensions_and_determinism() -> None:
    svc = MockEmbeddingService(dimensions=768)
    vec1 = svc.embed_query("Water pipe leakage")
    vec2 = svc.embed_query("Water pipe leakage")
    assert len(vec1) == 768
    assert vec1 == vec2  # deterministic

    other = svc.embed_query("Streetlight failure")
    assert vec1 != other

    # Document embedding
    doc_vecs = svc.embed_texts(["Chunk 1 text", "Chunk 2 text"], task_type="RETRIEVAL_DOCUMENT")
    assert len(doc_vecs) == 2
    assert len(doc_vecs[0]) == 768

    # Dimension validation failure
    with pytest.raises(EmbeddingDimensionError):
        _validate_vector([1.0, 2.0], expected_dim=768)

    with pytest.raises(EmbeddingDimensionError):
        _validate_vector([float("nan")] * 768, expected_dim=768)


def test_no_silent_mock_fallback_in_embedding_factory() -> None:
    # Even in development/test, requesting gemini without an API key must fail loudly.
    no_key_settings = Settings(
        _env_file=None,
        app_env="development",
        ai_embedding_provider="gemini",
        gemini_api_key=None,
    )
    with pytest.raises(EmbeddingError):
        get_embedding_service(no_key_settings)

    # Mock is returned only when explicitly configured or forced.
    mock_settings = Settings(
        _env_file=None,
        app_env="production",
        ai_embedding_provider="mock",
        gemini_api_key=None,
    )
    svc = get_embedding_service(mock_settings)
    assert isinstance(svc, MockEmbeddingService)


def test_migration_0012_sqlite_upgrade_downgrade_and_orm_match(tmp_path: Path) -> None:
    db_path = tmp_path / "mig0012_check.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = _build_alembic_cfg(db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    try:
        cols_after_upgrade = {c["name"]: c for c in inspect(engine).get_columns("knowledge_chunks")}
        orm_cols = set(KnowledgeChunk.__table__.columns.keys())
        assert orm_cols == set(cols_after_upgrade.keys())
        assert "embedding" in cols_after_upgrade
        assert cols_after_upgrade["embedding"]["nullable"] is True
    finally:
        engine.dispose()

    command.downgrade(cfg, "0011_phase47_kb_expiry_date")
    engine = create_db_engine(db_url)
    try:
        cols_after_downgrade = {c["name"] for c in inspect(engine).get_columns("knowledge_chunks")}
        assert "embedding" not in cols_after_downgrade
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    try:
        cols_after_reupgrade = {c["name"] for c in inspect(engine).get_columns("knowledge_chunks")}
        assert "embedding" in cols_after_reupgrade
    finally:
        engine.dispose()


def test_sqlite_migration_0012_and_ingestion(rag_env) -> None:  # noqa: F811
    _client, session_factory = rag_env
    _seed_rag_users(session_factory)
    svc = MockEmbeddingService(dimensions=768)

    with session_factory() as db:
        admin = db.scalar(select(User).where(User.role == UserRole.ADMIN.value))
        assert admin is not None

        req = KnowledgeDocumentIngestRequest(
            source_key="test-hybrid-sop",
            version=1,
            title="Test Hybrid SOP",
            department_id="D002",
            category_id="C004",
            source_origin=KnowledgeSourceOrigin.SYNTHETIC_DEMO,
            access_scope=KnowledgeAccessScope.PUBLIC_CITIZEN,
            content_format="text/plain",
            content_text="This is a test SOP for water supply complaints and leakages in Nanded city.",
        )
        doc, skipped, _superseded = ingest_knowledge_document(
            db, acting_admin=admin, payload=req, embedding_service=svc
        )
        assert doc.source_key == "test-hybrid-sop"
        assert not skipped

        chunks = list(
            db.scalars(
                select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.document_id)
            ).all()
        )
        assert len(chunks) >= 1
        assert chunks[0].embedding_status == KnowledgeEmbeddingStatus.INDEXED.value
        assert chunks[0].embedding_provider == "mock"
        assert chunks[0].embedding is not None
        assert len(chunks[0].embedding) == 768

        # Quota/API failure preserves PENDING_PGVECTOR and leaves embedding NULL.
        fail_req = KnowledgeDocumentIngestRequest(
            source_key="test-hybrid-sop-pending",
            version=1,
            title="Test Pending SOP",
            department_id="D002",
            category_id="C004",
            source_origin=KnowledgeSourceOrigin.SYNTHETIC_DEMO,
            access_scope=KnowledgeAccessScope.PUBLIC_CITIZEN,
            content_format="text/plain",
            content_text="This policy stays pending when the embedding API returns quota errors.",
        )
        fail_doc, _fskip, _fsup = ingest_knowledge_document(
            db, acting_admin=admin, payload=fail_req, embedding_service=_FailingEmbeddingService()
        )
        fail_chunks = list(
            db.scalars(
                select(KnowledgeChunk).where(KnowledgeChunk.document_id == fail_doc.document_id)
            ).all()
        )
        assert len(fail_chunks) >= 1
        assert fail_chunks[0].embedding_status == KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value
        assert fail_chunks[0].embedding is None
        assert fail_chunks[0].embedding_provider is None

        # Verify detect_pgvector_status & retrieve_knowledge_chunks honestly fall back on SQLite.
        py_ok, srv_ok, db_ok, mode = detect_pgvector_status(db)
        assert py_ok is True
        assert srv_ok is False
        assert db_ok is False
        assert mode == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"

        hits, ret_mode, insufficient, _conf = retrieve_knowledge_chunks(
            db,
            user=admin,
            query_text="water supply complaints leakages",
            top_k=5,
            min_relevance_score=0.05,
            embedding_service=svc,
        )
        assert ret_mode == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"
        assert insufficient is False
        assert any(h.source_key == "test-hybrid-sop" for h in hits)
        assert all(h.retrieval_source == "KEYWORD_LEXICAL" for h in hits)


def test_backfill_pending_embeddings(rag_env) -> None:  # noqa: F811
    _client, session_factory = rag_env
    _seed_rag_users(session_factory)
    svc = MockEmbeddingService(dimensions=768)

    original_text = "Some backfill test policy content text here."
    original_sha = "1" * 64

    with session_factory() as db:
        admin = db.scalar(select(User).where(User.role == UserRole.ADMIN.value))
        assert admin is not None
        doc = KnowledgeDocument(
            source_key="backfill-test-doc",
            version=1,
            title="Backfill Test",
            source_origin="SYNTHETIC_DEMO",
            is_synthetic=True,
            access_scope="PUBLIC_CITIZEN",
            status="ACTIVE",
            content_sha256="0" * 64,
            content_text=original_text,
            chunk_count=1,
            created_by_user_id=admin.user_id,
        )
        db.add(doc)
        db.flush()

        chunk = KnowledgeChunk(
            chunk_id="backfill-chunk-1",
            document_id=doc.document_id,
            chunk_index=0,
            chunk_text=original_text,
            content_sha256=original_sha,
            embedding_status=KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value,
            embedding=None,
        )
        db.add(chunk)
        db.commit()

        # Quota failure leaves chunk pending without mutating text/hash.
        proc_fail, idx_fail, cnt_fail = backfill_pending_embeddings(
            db, embedding_service=_FailingEmbeddingService()
        )
        assert proc_fail == 1 and idx_fail == 0 and cnt_fail == 1
        db.refresh(chunk)
        assert chunk.embedding_status == KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value
        assert chunk.embedding is None

        # Successful backfill persists vector and preserves immutable fields.
        processed, indexed, failed = backfill_pending_embeddings(
            db, embedding_service=svc
        )
        assert processed == 1 and indexed == 1 and failed == 0

        db.refresh(chunk)
        assert chunk.embedding_status == KnowledgeEmbeddingStatus.INDEXED.value
        assert chunk.embedding_provider == "mock"
        assert chunk.embedding is not None
        assert len(chunk.embedding) == 768
        assert chunk.chunk_text == original_text
        assert chunk.content_sha256 == original_sha
