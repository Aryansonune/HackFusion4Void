"""Regression tests for cross-DB SOP ingestion, D005/C009 coverage, hierarchical RAG & grounding."""

from datetime import date, timedelta
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, select

from app.ai.rag_kb_loader import ingest_knowledge_docs_dir
from app.ai.rag_retrieval import retrieve_knowledge_chunks
from app.config import settings
from app.core.security import hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.ingestion.loader import ingest_datasets
from app.models import (
    KnowledgeAccessScope,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentStatus,
    KnowledgeSourceOrigin,
    User,
    UserRole,
)
from app.schemas.knowledge import KnowledgeDocumentIngestRequest, RagQueryRequest
from app.services.rag_service import (
    execute_rag_query,
    get_rag_llm_gateway,
    ingest_knowledge_document,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNTHETIC_DATA_DIR = BACKEND_DIR.parent / "data" / "synthetic"
DOCS_DIR = SYNTHETIC_DATA_DIR / "knowledge_docs"


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def kb_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase418_rag.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    monkeypatch.setattr(settings, "ai_provider", "mock")
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    pw_hash = hash_password("StrongTestPass!123")

    with session_factory() as db:
        ingest_datasets(db, SYNTHETIC_DATA_DIR)
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.kb418@nanded.demo.invalid",
            full_name="Admin KB",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        d005_officer = User(
            user_id=str(uuid.uuid4()),
            email="off.d005.418@nanded.demo.invalid",
            full_name="D005 Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            is_active=True,
            token_version=1,
        )
        d002_officer = User(
            user_id=str(uuid.uuid4()),
            email="off.d002.418@nanded.demo.invalid",
            full_name="D002 Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, d005_officer, d002_officer])
        db.commit()
        db.refresh(admin)
        db.refresh(d005_officer)
        db.refresh(d002_officer)

    try:
        yield {
            "session_factory": session_factory,
            "admin": admin,
            "d005_officer": d005_officer,
            "d002_officer": d002_officer,
        }
    finally:
        engine.dispose()


def test_ingest_all_markdown_sops_and_idempotency(kb_db) -> None:
    sf = kb_db["session_factory"]
    admin = kb_db["admin"]
    with sf() as db:
        first = ingest_knowledge_docs_dir(db, acting_admin=admin, docs_dir=DOCS_DIR)
        assert first["files"] == 7
        assert first["ingested"] == 7
        assert first["skipped"] == 0
        doc_count = db.scalar(select(func.count(KnowledgeDocument.document_id)))
        chunk_count = db.scalar(select(func.count(KnowledgeChunk.chunk_id)))
        assert doc_count == 7
        assert chunk_count >= 7

        second = ingest_knowledge_docs_dir(db, acting_admin=admin, docs_dir=DOCS_DIR)
        assert second["ingested"] == 0
        assert second["skipped"] == 7
        assert db.scalar(select(func.count(KnowledgeDocument.document_id))) == 7
        assert db.scalar(select(func.count(KnowledgeChunk.chunk_id))) == chunk_count


def test_d005_c009_retrieves_streetlight_sop_and_excludes_c010_and_unauthorized(kb_db) -> None:
    sf = kb_db["session_factory"]
    admin = kb_db["admin"]
    d005_officer = kb_db["d005_officer"]
    d002_officer = kb_db["d002_officer"]

    with sf() as db:
        ingest_knowledge_docs_dir(db, acting_admin=admin, docs_dir=DOCS_DIR)

        hits, mode, insufficient, _ = retrieve_knowledge_chunks(
            db,
            user=d005_officer,
            query_text="Which authorized SOP applies to streetlight failure complaints in department D005?",
            department_id="D005",
            category_id="C009",
        )
        assert mode == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"
        assert not insufficient
        assert len(hits) >= 1
        assert all(h.source_key == "synthetic-streetlight-maintenance-sop" for h in hits)
        assert all(h.category_id == "C009" and h.department_id == "D005" for h in hits)
        assert all(h.source_key != "synthetic-electricity-safety-sop" for h in hits)

        # Citation metadata matches actual DB record
        db_chunk = db.get(KnowledgeChunk, hits[0].chunk_id)
        db_doc = db.get(KnowledgeDocument, hits[0].document_id)
        assert db_chunk is not None and db_doc is not None
        assert db_doc.title == hits[0].title

        # Unauthorized D002 officer cannot retrieve D005 OFFICER_DEPARTMENT doc
        d002_hits, _, _, _ = retrieve_knowledge_chunks(
            db,
            user=d002_officer,
            query_text="streetlight failure maintenance",
            department_id="D005",
            category_id="C009",
        )
        assert all(h.source_key != "synthetic-streetlight-maintenance-sop" for h in d002_hits)

        # OFFICER cannot retrieve ADMIN_ONLY protected-handling SOP
        admin_only_hits, _, _, _ = retrieve_knowledge_chunks(
            db,
            user=d005_officer,
            query_text="Protected and Sensitive Grievance Handling",
        )
        assert all(h.source_key != "synthetic-protected-handling-sop" for h in admin_only_hits)


def test_hierarchical_dept_wide_fallback_expired_and_historical_isolation(kb_db) -> None:
    sf = kb_db["session_factory"]
    admin = kb_db["admin"]
    d005_officer = kb_db["d005_officer"]

    with sf() as db:
        # Add a department-wide D002 SOP (category_id=None) and an expired D002 SOP
        ingest_knowledge_document(
            db,
            acting_admin=admin,
            payload=KnowledgeDocumentIngestRequest(
                source_key="d002-dept-wide-sop",
                version=1,
                title="Water Supply Department General Operations SOP",
                department_id="D002",
                category_id=None,
                source_origin=KnowledgeSourceOrigin.SYNTHETIC_DEMO,
                is_synthetic=True,
                access_scope=KnowledgeAccessScope.OFFICER_DEPARTMENT,
                effective_date=date(2026, 1, 1),
                content_format="text/markdown",
                content_text="# Water Supply General Operations\nAll water supply complaints follow ward inspection.",
            ),
        )
        ingest_knowledge_document(
            db,
            acting_admin=admin,
            payload=KnowledgeDocumentIngestRequest(
                source_key="d002-expired-sop",
                version=1,
                title="Expired Water Tariff SOP",
                department_id="D002",
                category_id="C005",
                source_origin=KnowledgeSourceOrigin.SYNTHETIC_DEMO,
                is_synthetic=True,
                access_scope=KnowledgeAccessScope.OFFICER_ALL,
                effective_date=date(2025, 1, 1),
                expiry_date=utc_now().date() - timedelta(days=1),
                content_format="text/markdown",
                content_text="# Expired Tariff\nWater quality tariff obsolete rule.",
            ),
        )
        db.commit()

        # C005 has only an expired doc -> falls back to Tier 2 department-wide D002 SOP
        d002_officer = kb_db["d002_officer"]
        hits, _, insufficient, _ = retrieve_knowledge_chunks(
            db,
            user=d002_officer,
            query_text="water supply ward inspection tariff",
            department_id="D002",
            category_id="C005",
        )
        assert not insufficient
        assert any(h.source_key == "d002-dept-wide-sop" for h in hits)
        assert all(h.source_key != "d002-expired-sop" for h in hits)

        # Unrelated query with zero matching KB docs returns insufficient evidence and never cites historical cases
        rag_res = execute_rag_query(
            db,
            user=d005_officer,
            payload=RagQueryRequest(
                query="quantum spaceport orbital launch permit",
                department_id="D005",
                category_id="C009",
                include_historical_cases=True,
            ),
            llm_gateway=get_rag_llm_gateway(),
        )
        assert rag_res.insufficient_evidence is True
        assert rag_res.cited_chunk_ids == []
        assert rag_res.retrieved_evidence == []
