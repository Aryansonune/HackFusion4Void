"""Phase 4.4 tests & offline evaluation harness: KB ingestion, versioning, RBAC, keyword/RRF retrieval, RAG citations."""

from pathlib import Path
import time
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.ai import AIConfig, AIProviderName, LLMGateway, MockLLMProvider, MockStep
from app.ai.rag_contracts import RAGModelAnswerOutput
from app.ai.rag_ingestion import (
    chunk_document_text,
    normalize_document_text,
    validate_content_format,
    validate_source_key,
)
from app.ai.rag_retrieval import is_pgvector_python_installed, reciprocal_rank_fusion
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import AuditLog, KnowledgeChunk, KnowledgeDocument, User, UserRole
from app.services.rag_service import get_rag_llm_gateway

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase44RagJwtSecretKey_WithStrongEntropy_123456"

SYNTHETIC_DOCS = [
    {
        "source_key": "nanded-water-supply-policy",
        "version": 1,
        "title": "Nanded Water Supply Irregularity Guideline (Synthetic Demo)",
        "department_id": "D002",
        "category_id": "C004",
        "access_scope": "OFFICER_DEPARTMENT",
        "content_text": (
            "Synthetic demo guideline for Nanded Water Supply Department. "
            "Irregular drinking water supply complaints require field valve inspection within 5 days. "
            "Officers should verify pipeline pressure logs and schedule tanker relief if outage exceeds 48 hours."
        ),
    },
    {
        "source_key": "nanded-water-supply-policy",
        "version": 2,
        "title": "Nanded Water Supply Irregularity Guideline v2 (Synthetic Demo)",
        "department_id": "D002",
        "category_id": "C004",
        "access_scope": "OFFICER_DEPARTMENT",
        "content_text": (
            "Updated synthetic demo guideline v2 for Nanded Water Supply Department. "
            "Irregular drinking water supply disruptions over 36 hours escalate for tanker deployment. "
            "Field valve inspection SLA remains 5 days with citizen confirmation before closure."
        ),
    },
    {
        "source_key": "nanded-electrical-hazard-sop",
        "version": 1,
        "title": "Exposed Wire & Electrical Hazard SOP (Synthetic Demo)",
        "department_id": "D005",
        "category_id": "C010",
        "access_scope": "OFFICER_DEPARTMENT",
        "content_text": (
            "Synthetic demo SOP for Electricity Distribution Department. "
            "Exposed live wires are sensitive critical safety hazards with 1-day SLA. "
            "Mandatory human review applies; never auto-close electrical hazard complaints."
        ),
    },
    {
        "source_key": "nanded-roads-pothole-sop",
        "version": 1,
        "title": "Road Damage & Pothole Repair Procedure (Synthetic Demo)",
        "department_id": "D001",
        "category_id": "C001",
        "access_scope": "OFFICER_ALL",
        "content_text": (
            "Synthetic demo procedure for Public Works Department. "
            "Main road potholes require photographic verification and cold-mix patching within 5 days. "
            "Coordinate with traffic safety officers for major Degloor corridor repairs."
        ),
    },
    {
        "source_key": "nanded-citizen-charter-public",
        "version": 1,
        "title": "Citizen Grievance Transparency Charter (Synthetic Demo)",
        "department_id": None,
        "category_id": None,
        "access_scope": "PUBLIC_CITIZEN",
        "content_text": (
            "Synthetic demo citizen charter. Citizens must explicitly confirm submission before routing. "
            "Protected complaints hide citizen identity from operational officers and admins. "
            "All grievance notifications are simulated only."
        ),
    },
    {
        "source_key": "nanded-admin-escalation-notes",
        "version": 1,
        "title": "Internal Admin Escalation Policy (Synthetic Demo)",
        "department_id": None,
        "category_id": None,
        "access_scope": "ADMIN_ONLY",
        "content_text": (
            "Synthetic demo internal admin escalation memo. "
            "Disputed rejections require supervisor adjudication and preserve original outcome evidence."
        ),
    },
]


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _build_mock_rag_gateway(steps: list[MockStep]) -> LLMGateway:
    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    return LLMGateway(config=ai_cfg, provider=MockLLMProvider(scripted_steps=steps))


@pytest.fixture()
def rag_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase4_rag.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    # Ensure offline RAG tests never call live Gemini APIs.
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "ai_embedding_provider", "gemini")

    command.upgrade(_build_alembic_cfg(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        ingest_datasets(db, dataset_dir=DATASET_DIR)
        db.commit()

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield client, session_factory

    app.dependency_overrides.clear()
    engine.dispose()


def _seed_rag_users(session_factory) -> dict[str, str]:
    pw_hash = hash_password("StrongRagPass!123")
    with session_factory() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.rag@nanded.demo.invalid",
            full_name="RAG Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        officer_d002 = User(
            user_id=str(uuid.uuid4()),
            email="officer.water.rag@nanded.demo.invalid",
            full_name="Water Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d001 = User(
            user_id=str(uuid.uuid4()),
            email="officer.pwd.rag@nanded.demo.invalid",
            full_name="PWD Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="citizen.rag@nanded.demo.invalid",
            full_name="Citizen RAG",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, officer_d002, officer_d001, citizen])
        db.commit()

        return {
            "admin": create_access_token(
                user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d002": create_access_token(
                user_id=officer_d002.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d001": create_access_token(
                user_id=officer_d001.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "citizen": create_access_token(
                user_id=citizen.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
        }


def test_ingestion_validation_chunking_and_rrf() -> None:
    assert validate_source_key("Nanded-Water_v1") == "nanded-water_v1"
    with pytest.raises(ValueError):
        validate_source_key("invalid key!!")
    with pytest.raises(ValueError):
        validate_content_format("application/x-executable")
    with pytest.raises(ValueError):
        normalize_document_text("too short")

    long_text = ("Water supply inspection guideline sentence. " * 35).strip()
    chunks = chunk_document_text(long_text, source_key="water-doc", version=1, chunk_size_chars=300, chunk_overlap_chars=60)
    assert len(chunks) >= 3
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert all(len(c.content_sha256) == 64 for c in chunks)

    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "c", "d"]], k=60)
    assert fused[0][0] == "b"
    assert fused[1][0] == "c"


def test_kb_idempotent_ingestion_versioning_superseding_and_diagnostics(rag_env) -> None:
    client, _sf = rag_env
    toks = _seed_rag_users(rag_env[1])
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}

    # Ingest v1
    r1 = client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=SYNTHETIC_DOCS[0])
    assert r1.status_code == 201, r1.text
    assert r1.json()["idempotent_skip"] is False
    assert r1.json()["superseded_versions"] == 0

    # Re-ingest identical v1 -> idempotent skip
    r1_dup = client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=SYNTHETIC_DOCS[0])
    assert r1_dup.status_code == 201
    assert r1_dup.json()["idempotent_skip"] is True

    # Re-ingest v1 with modified content -> 409 Conflict
    tampered = {**SYNTHETIC_DOCS[0], "content_text": "Different policy content attempting overwrite of v1."}
    assert client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=tampered).status_code == 409

    # Ingest v2 -> deterministically supersedes v1
    r2 = client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=SYNTHETIC_DOCS[1])
    assert r2.status_code == 201
    assert r2.json()["superseded_versions"] == 1

    r_vers = client.get("/api/v1/admin/knowledge/documents/nanded-water-supply-policy/versions", headers=admin_hdr)
    assert r_vers.status_code == 200
    statuses = {d["version"]: d["status"] for d in r_vers.json()["items"]}
    assert statuses == {2: "ACTIVE", 1: "SUPERSEDED"}

    # Honest diagnostics: DB pgvector extension is NOT enabled on SQLite / NOT faked
    diag = client.get("/api/v1/admin/knowledge/diagnostics", headers=admin_hdr).json()
    assert diag["retrieval_mode"] == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"
    assert diag["pgvector_python_installed"] is is_pgvector_python_installed()
    assert diag["pgvector_db_extension_enabled"] is False
    assert diag["active_documents"] == 1
    assert diag["superseded_documents"] == 1
    assert diag["pending_pgvector_chunks"] == diag["total_chunks"]


def test_rbac_access_control_cross_dept_isolation_and_eval_metrics(rag_env) -> None:
    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    pwd_hdr = {"Authorization": f"Bearer {toks['officer_d001']}"}
    cit_hdr = {"Authorization": f"Bearer {toks['citizen']}"}

    for doc in SYNTHETIC_DOCS:
        assert client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=doc).status_code == 201

    # Citizen blocked from admin KB management and officer RAG endpoints (403)
    assert client.get("/api/v1/admin/knowledge/documents", headers=cit_hdr).status_code == 403
    assert client.post("/api/v1/knowledge/search", headers=cit_hdr, json={"query": "water supply"}).status_code == 403
    assert client.post("/api/v1/knowledge/rag-query", headers=cit_hdr, json={"query": "water supply"}).status_code == 403

    # Cross-department officer query explicitly denied (403)
    r_cross = client.post(
        "/api/v1/knowledge/search",
        headers=pwd_hdr,
        json={"query": "water supply", "department_id": "D002"},
    )
    assert r_cross.status_code == 403

    # Water officer cannot see ADMIN_ONLY or D005 electrical SOP
    r_water = client.post(
        "/api/v1/knowledge/search",
        headers=water_hdr,
        json={"query": "exposed live wire hazard escalation adjudication", "top_k": 5, "min_relevance_score": 0.05},
    )
    assert r_water.status_code == 200
    keys = {h["source_key"] for h in r_water.json()["hits"]}
    assert "nanded-electrical-hazard-sop" not in keys
    assert "nanded-admin-escalation-notes" not in keys

    # Offline evaluation measurement (Recall@3 & Latency) across synthetic golden queries
    eval_queries = [
        ("drinking water outage tanker deployment", "nanded-water-supply-policy"),
        ("potholes main road Degloor cold-mix patching", "nanded-roads-pothole-sop"),
        ("exposed live wire critical safety hazard", "nanded-electrical-hazard-sop"),
        ("disputed rejection supervisor adjudication", "nanded-admin-escalation-notes"),
    ]
    recall_hits = 0
    latencies_ms: list[float] = []
    for q_text, expected_key in eval_queries:
        t0 = time.perf_counter()
        resp = client.post(
            "/api/v1/knowledge/search",
            headers=admin_hdr,
            json={"query": q_text, "top_k": 3},
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert resp.status_code == 200
        returned_keys = [h["source_key"] for h in resp.json()["hits"]]
        if expected_key in returned_keys:
            recall_hits += 1

    recall_at_3 = recall_hits / len(eval_queries)
    assert recall_at_3 == 1.0, f"Measured Recall@3={recall_at_3:.2f}, latencies={latencies_ms}"


def test_rag_citation_validation_low_evidence_conflict_and_audit_privacy(rag_env) -> None:
    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}

    for doc in SYNTHETIC_DOCS[:2]:
        assert client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=doc).status_code == 201

    # 1. Low-evidence refusal (zero relevant hits -> refuses without calling LLM)
    r_low = client.post(
        "/api/v1/knowledge/rag-query",
        headers=water_hdr,
        json={"query": "quantum teleportation taxation tariff"},
    )
    assert r_low.status_code == 200
    assert r_low.json()["insufficient_evidence"] is True
    assert r_low.json()["cited_chunk_ids"] == []
    assert r_low.json()["retrieved_evidence"] == []

    # 2. Fabricated citation stripping & conflict detection (admin includes superseded v1 + active v2)
    search_res = client.post(
        "/api/v1/knowledge/search",
        headers=admin_hdr,
        json={"query": "drinking water tanker", "include_superseded": True, "top_k": 5},
    ).json()
    assert search_res["conflicting_evidence"] is True
    real_chunk_id = search_res["hits"][0]["chunk_id"]

    gw = _build_mock_rag_gateway(
        [
            MockStep(
                payload=RAGModelAnswerOutput(
                    answer="Water supply disruptions escalate for tanker relief per synthetic demo guidelines.",
                    cited_chunk_ids=[real_chunk_id, "fabricated-chunk-id-9999"],
                    insufficient_evidence=False,
                    conflicting_evidence_notes=["v1 specifies 48 hours while v2 specifies 36 hours."],
                    recommended_officer_action="Apply active v2 guideline and verify field pressure logs.",
                )
            )
        ]
    )
    app.dependency_overrides[get_rag_llm_gateway] = lambda: gw

    r_rag = client.post(
        "/api/v1/knowledge/rag-query",
        headers=admin_hdr,
        json={
            "query": "drinking water tanker 9876543210 citizen@example.com",
            "include_superseded": True,
            "top_k": 5,
        },
    )
    assert r_rag.status_code == 200, r_rag.text
    body = r_rag.json()
    assert body["advisory_only"] is True
    assert body["retrieval_mode"] == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"
    assert body["cited_chunk_ids"] == [real_chunk_id]
    assert body["invalid_citations_rejected"] == 1
    assert body["conflicting_evidence"] is True

    # Audit PII safety check
    with sf() as db:
        audits = list(db.scalars(select(AuditLog)).all())
        actions = {a.action for a in audits}
        assert "AI_KB_DOCUMENT_INGESTED" in actions
        assert "AI_RAG_RETRIEVED" in actions
        assert "AI_RAG_CITATION_VALIDATION_FAILED" in actions
        for audit in audits:
            blob = f"{audit.summary} {audit.metadata_json}"
            assert "9876543210" not in blob
            assert "citizen@example.com" not in blob
            assert "tanker deployment" not in blob


def test_migration_0008_downgrade_and_upgrade(tmp_path: Path) -> None:
    mig_db = tmp_path / "mig0008.db"
    cfg = _build_alembic_cfg(f"sqlite:///{mig_db.as_posix()}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0007_phase43_triage_routing")
    command.upgrade(cfg, "head")


def test_audit_regression_fixes_chunk_collision_nfc_unassigned_officer_and_excerpt(
    rag_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}

    # 1. Chunk IDs do not collide when two distinct source_keys share a 28-char prefix
    shared_body = (
        "Municipal drinking water inspection rule applies to all wards with pressure logs "
        "and mandatory supervisor verification prior to resolution confirmation."
    )
    key_a = "nanded-municipal-corporation-dept-alpha-policy"
    key_b = "nanded-municipal-corporation-dept-beta-policy"
    chunks_a = chunk_document_text(shared_body, source_key=key_a, version=1)
    chunks_b = chunk_document_text(shared_body, source_key=key_b, version=1)
    assert chunks_a[0].chunk_id != chunks_b[0].chunk_id

    # 2. Unicode NFC normalization produces identical content for composed vs decomposed forms
    decomposed = "Cafe\u0301 municipal water grievance policy guideline text."
    composed = "Caf\u00e9 municipal water grievance policy guideline text."
    assert normalize_document_text(decomposed) == normalize_document_text(composed)

    # 3. Defense-in-depth: even if an in-memory OFFICER has department_id=None,
    #    explicitly requesting a department fails closed with 403 (DB also enforces
    #    ck_users_officer_dept_consistency).
    from fastapi import HTTPException
    from app.services import rag_service

    audit_calls: list[dict] = []
    monkeypatch.setattr(
        rag_service,
        "record_business_failure_audit",
        lambda _db, **kw: audit_calls.append(kw),
    )
    unassigned = User(
        user_id=str(uuid.uuid4()),
        email="officer.unassigned.rag@nanded.demo.invalid",
        full_name="Unassigned Officer",
        password_hash="unused",
        role=UserRole.OFFICER.value,
        department_id=None,
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    with sf() as db:
        with pytest.raises(HTTPException) as exc_info:
            rag_service._enforce_officer_dept_request(db, user=unassigned, requested_dept_id="D002")
        assert exc_info.value.status_code == 403
        assert len(audit_calls) == 1
        assert audit_calls[0]["action"] == "AI_RAG_ACCESS_DENIED"

    # 4. Chunks between 501 and 600 characters are not silently truncated at 500 chars
    tail_marker = "FINAL_SLA_MARKER_575"
    body_575 = ("Water valve maintenance checklist item verified. " * 11)[:545] + f" {tail_marker}."
    assert 500 < len(body_575) <= 600
    r_ing = client.post(
        "/api/v1/admin/knowledge/documents",
        headers=admin_hdr,
        json={
            "source_key": "water-excerpt-length-check",
            "version": 1,
            "title": "Water Excerpt Length Check (Synthetic Demo)",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_ALL",
            "content_text": body_575,
        },
    )
    assert r_ing.status_code == 201, r_ing.text
    r_search = client.post(
        "/api/v1/knowledge/search",
        headers=admin_hdr,
        json={"query": tail_marker, "top_k": 3},
    )
    assert r_search.status_code == 200
    assert any(tail_marker in h["excerpt"] for h in r_search.json()["hits"])


def test_policy_validity_filtering_and_synthetic_corpus_files(rag_env) -> None:
    from datetime import date

    from app.ai.rag_retrieval import retrieve_knowledge_chunks

    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}

    # All 7 synthetic demo policy Markdown files exist and are clearly labeled
    docs_dir = DATASET_DIR / "knowledge_docs"
    md_files = sorted(p for p in docs_dir.glob("*.md") if p.name.lower() != "readme.md")
    assert len(md_files) == 7
    for md_path in md_files:
        raw = md_path.read_text(encoding="utf-8")
        assert "SYNTHETIC DEMO POLICY" in raw
        norm = normalize_document_text(raw)
        chunks = chunk_document_text(norm, source_key=md_path.stem.replace("_", "-"), version=1)
        assert len(chunks) >= 1

    # 2. Invalid date range (expiry_date < effective_date) rejected with 422
    r_bad = client.post(
        "/api/v1/admin/knowledge/documents",
        headers=admin_hdr,
        json={
            "source_key": "validity-bad-dates",
            "version": 1,
            "title": "Invalid Date Window Policy",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_DEPARTMENT",
            "effective_date": "2026-06-01",
            "expiry_date": "2026-05-01",
            "content_text": "Synthetic valve inspection guidance with invalid date range.",
        },
    )
    assert r_bad.status_code == 422

    # 3. Seed 4 documents covering current, future, expired, and no-expiry windows
    docs = [
        {
            "source_key": "validity-current-sop",
            "version": 1,
            "title": "Current Active Water Valve Policy",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_DEPARTMENT",
            "effective_date": "2026-01-01",
            "expiry_date": "2026-12-31",
            "content_text": "Synthetic valve inspection guidance token VALIDITY_TOKEN_UNIQUE current window.",
        },
        {
            "source_key": "validity-future-sop",
            "version": 1,
            "title": "Future Effective Water Valve Policy",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_DEPARTMENT",
            "effective_date": "2027-06-01",
            "expiry_date": "2027-12-31",
            "content_text": "Synthetic valve inspection guidance token VALIDITY_TOKEN_UNIQUE future window.",
        },
        {
            "source_key": "validity-expired-sop",
            "version": 1,
            "title": "Expired Water Valve Policy",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_DEPARTMENT",
            "effective_date": "2025-01-01",
            "expiry_date": "2025-12-31",
            "content_text": "Synthetic valve inspection guidance token VALIDITY_TOKEN_UNIQUE expired window.",
        },
        {
            "source_key": "validity-open-ended-sop",
            "version": 1,
            "title": "Open Ended Water Valve Policy",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_DEPARTMENT",
            "effective_date": "2026-01-01",
            "expiry_date": None,
            "content_text": "Synthetic valve inspection guidance token VALIDITY_TOKEN_UNIQUE no expiry window.",
        },
    ]
    for doc in docs:
        resp = client.post("/api/v1/admin/knowledge/documents", headers=admin_hdr, json=doc)
        assert resp.status_code == 201, resp.text

    # 4. Retrieve as of 2026-06-15 -> only current + open-ended returned (future & expired excluded)
    with sf() as db:
        water_user = db.scalar(select(User).where(User.email == "officer.water.rag@nanded.demo.invalid"))
        pwd_user = db.scalar(select(User).where(User.email == "officer.pwd.rag@nanded.demo.invalid"))
        assert water_user is not None and pwd_user is not None

        hits, _mode, insufficient, _conflict = retrieve_knowledge_chunks(
            db,
            user=water_user,
            query_text="VALIDITY_TOKEN_UNIQUE valve inspection",
            top_k=10,
            min_relevance_score=0.05,
            as_of_date=date(2026, 6, 15),
        )
        assert insufficient is False
        returned_keys = {h.source_key for h in hits}
        assert returned_keys == {"validity-current-sop", "validity-open-ended-sop"}

        # Access-scope / department isolation remains intact alongside validity filter
        pwd_hits, _m2, _ins2, _c2 = retrieve_knowledge_chunks(
            db,
            user=pwd_user,
            query_text="VALIDITY_TOKEN_UNIQUE valve inspection",
            top_k=10,
            min_relevance_score=0.05,
            as_of_date=date(2026, 6, 15),
        )
        assert pwd_hits == []

    # 5. API path also respects validity & department filter cleanly
    r_api = client.post(
        "/api/v1/knowledge/search",
        headers=water_hdr,
        json={"query": "VALIDITY_TOKEN_UNIQUE valve inspection", "top_k": 10, "min_relevance_score": 0.05},
    )
    assert r_api.status_code == 200
    assert {h["source_key"] for h in r_api.json()["hits"]} == {
        "validity-current-sop",
        "validity-open-ended-sop",
    }


def test_migration_0011_downgrade_and_upgrade(tmp_path: Path) -> None:
    mig_db = tmp_path / "mig0011.db"
    cfg = _build_alembic_cfg(f"sqlite:///{mig_db.as_posix()}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0010_phase46_sla_escalations")
    command.upgrade(cfg, "head")


def test_rag_redacts_pii_in_evidence_and_devanagari_identifiers(rag_env) -> None:
    from app.ai.redaction import redact_grievance_text

    # 1. Devanagari mobile & Aadhaar-like IDs are redacted deterministically
    dev_sample = "माझा मोबाईल ९८७६५४३२१० आणि आधार १२३४ ५६७८ ९०१२ आहे; Ward 4."
    dev_res = redact_grievance_text(dev_sample, policy_sensitive=False, policy_identity_hiding=False)
    assert "९८७६५४३२१०" not in dev_res.redacted_text
    assert "१२३४ ५६७८ ९०१२" not in dev_res.redacted_text
    assert "Ward 4" in dev_res.redacted_text
    assert dev_res.summary.phone_count >= 1
    assert dev_res.summary.aadhaar_like_count >= 1

    # 2. Outbound RAG prompt redacts PII inside BOTH query AND retrieved KB evidence chunks
    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    r_ing = client.post(
        "/api/v1/admin/knowledge/documents",
        headers=admin_hdr,
        json={
            "source_key": "water-pii-redaction-check",
            "version": 1,
            "title": "Water Valve SOP Redaction Check",
            "department_id": "D002",
            "category_id": "C004",
            "access_scope": "OFFICER_ALL",
            "content_text": (
                "Synthetic water valve inspection procedure. "
                "Accidental contact 9876543210 and demo@example.com with PAN ABCDE1234F."
            ),
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    captured_prompts: list[str] = []

    class _CapturingMockProvider(MockLLMProvider):
        def generate_structured(self, request, **kwargs):
            captured_prompts.append(request.user_content)
            return super().generate_structured(request, **kwargs)

    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    gw = LLMGateway(
        config=ai_cfg,
        provider=_CapturingMockProvider(
            scripted_steps=[
                MockStep(
                    payload=RAGModelAnswerOutput(
                        answer="Inspect the water valve per the synthetic demo procedure.",
                        cited_chunk_ids=[],
                        insufficient_evidence=False,
                        conflicting_evidence_notes=[],
                        recommended_officer_action="Schedule field valve inspection.",
                    )
                )
            ]
        ),
    )
    app.dependency_overrides[get_rag_llm_gateway] = lambda: gw

    r_q = client.post(
        "/api/v1/knowledge/rag-query",
        headers=admin_hdr,
        json={"query": "water valve inspection ९८७६५४३२१० citizen@example.com"},
    )
    assert r_q.status_code == 200, r_q.text
    assert len(captured_prompts) == 1
    sent = captured_prompts[0]
    for leaked in ("9876543210", "९८७६५४३२१०", "demo@example.com", "citizen@example.com", "ABCDE1234F"):
        assert leaked not in sent, f"PII leaked into outbound LLM prompt: {leaked}"


def test_historical_grievance_memory_rbac_and_redaction(rag_env) -> None:
    """Historical grievance memory enforces CITIZEN exclusion, OFFICER dept/sensitivity isolation, and PII redaction."""
    from datetime import date
    from app.models.grievance_history import MockGrievanceHistory
    from app.models.user import User
    from app.ai.rag_retrieval import retrieve_historical_cases

    client, sf = rag_env
    toks = _seed_rag_users(sf)

    with sf() as db:
        db.add_all(
            [
                MockGrievanceHistory(
                    grievance_id="HIST-D001-PUB",
                    complaint_text="Broken pipeline water supply leak near ward 4; call 9876543210 or mail leak@example.com",
                    category_id="C001",
                    category="Water Supply",
                    subcategory="Pipeline Leak",
                    department_id="D001",
                    broad_location_taluka="Pune",
                    broad_location_locality="Ward 4",
                    submission_date=date(2025, 1, 10),
                    resolution_date=date(2025, 1, 12),
                    status="RESOLVED",
                    resolution_text="Replaced main water valve and flushed supply line.",
                    citizen_feedback="Satisfied",
                    priority="HIGH",
                    sla_days=3,
                    sensitive=False,
                    identity_hiding=False,
                    resolution_actor="OFFICER",
                    ai_auto_closed=False,
                    data_origin="SYNTHETIC_DEMO",
                ),
                MockGrievanceHistory(
                    grievance_id="HIST-D001-SENS",
                    complaint_text="Sensitive water supply harassment complaint near ward 4",
                    category_id="C001",
                    category="Water Supply",
                    subcategory="Harassment",
                    department_id="D001",
                    broad_location_taluka="Pune",
                    broad_location_locality="Ward 4",
                    submission_date=date(2025, 1, 11),
                    resolution_date=None,
                    status="UNDER_HUMAN_REVIEW",
                    resolution_text="Escalated to vigilance.",
                    citizen_feedback="Pending",
                    priority="CRITICAL",
                    sla_days=2,
                    sensitive=True,
                    identity_hiding=True,
                    resolution_actor="ADMIN",
                    ai_auto_closed=False,
                    data_origin="SYNTHETIC_DEMO",
                ),
                MockGrievanceHistory(
                    grievance_id="HIST-D002-PUB",
                    complaint_text="Water logging on main road pothole repair needed",
                    category_id="C004",
                    category="Roads",
                    subcategory="Water Logging",
                    department_id="D002",
                    broad_location_taluka="Pune",
                    broad_location_locality="Ward 8",
                    submission_date=date(2025, 1, 12),
                    resolution_date=date(2025, 1, 14),
                    status="RESOLVED",
                    resolution_text="Cleared storm drain.",
                    citizen_feedback="Satisfied",
                    priority="MEDIUM",
                    sla_days=5,
                    sensitive=False,
                    identity_hiding=False,
                    resolution_actor="OFFICER",
                    ai_auto_closed=False,
                    data_origin="SYNTHETIC_DEMO",
                ),
            ]
        )
        db.commit()

        citizen_user = db.query(User).filter(User.email == "citizen.rag@nanded.demo.invalid").one()
        officer_d1 = db.query(User).filter(User.email == "officer.pwd.rag@nanded.demo.invalid").one()
        admin_user = db.query(User).filter(User.email == "admin.rag@nanded.demo.invalid").one()

        assert (
            retrieve_historical_cases(
                db,
                user=citizen_user,
                query_text="water supply pipeline leak",
                top_k=5,
                min_relevance_score=0.05,
            )
            == []
        )

        off_hits = retrieve_historical_cases(
            db,
            user=officer_d1,
            query_text="water supply pipeline leak",
            top_k=10,
            min_relevance_score=0.05,
        )
        off_ids = {h.grievance_id for h in off_hits}
        assert "HIST-D001-PUB" in off_ids
        assert "HIST-D001-SENS" not in off_ids
        assert "HIST-D002-PUB" not in off_ids

        pub_hit = next(h for h in off_hits if h.grievance_id == "HIST-D001-PUB")
        assert "9876543210" not in pub_hit.complaint_excerpt
        assert "leak@example.com" not in pub_hit.complaint_excerpt

        adm_hits = retrieve_historical_cases(
            db,
            user=admin_user,
            query_text="water supply harassment pipeline",
            top_k=10,
            min_relevance_score=0.05,
        )
        adm_ids = {h.grievance_id for h in adm_hits}
        assert "HIST-D001-PUB" in adm_ids
        assert "HIST-D001-SENS" in adm_ids

    r_search = client.post(
        "/api/v1/knowledge/search",
        headers={"Authorization": f"Bearer {toks['officer_d001']}"},
        json={"query": "water supply pipeline leak", "top_k": 5, "min_relevance_score": 0.05},
    )
    assert r_search.status_code == 200, r_search.text
    body = r_search.json()
    assert any(h["grievance_id"] == "HIST-D001-PUB" for h in body["historical_cases"])


def test_rag_query_includes_historical_grievance_memory_context(rag_env) -> None:
    """RAG query returns historical_cases and passes historical context to LLM without relaxing chunk citation checks."""
    client, sf = rag_env
    toks = _seed_rag_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}

    r_ing = client.post(
        "/api/v1/admin/knowledge/documents",
        headers=admin_hdr,
        json={
            "source_key": "water-hist-mem-sop",
            "version": 1,
            "title": "Water Supply Pipeline Leak SOP",
            "department_id": "D001",
            "category_id": "C001",
            "access_scope": "OFFICER_ALL",
            "content_text": "Synthetic SOP: inspect broken water supply pipeline valves within 24 hours.",
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    r_search = client.post(
        "/api/v1/knowledge/search",
        headers=admin_hdr,
        json={"query": "water supply pipeline", "top_k": 3, "min_relevance_score": 0.05},
    )
    assert r_search.status_code == 200, r_search.text
    chunk_id = r_search.json()["hits"][0]["chunk_id"]

    captured_prompts: list[str] = []

    class _CapturingMockProvider(MockLLMProvider):
        def generate_structured(self, request, **kwargs):
            captured_prompts.append(request.user_content)
            return super().generate_structured(request, **kwargs)

    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    gw = LLMGateway(
        config=ai_cfg,
        provider=_CapturingMockProvider(
            scripted_steps=[
                MockStep(
                    payload=RAGModelAnswerOutput(
                        answer="Inspect broken water supply pipeline valves per SOP and historical precedent.",
                        cited_chunk_ids=[chunk_id],
                        insufficient_evidence=False,
                        conflicting_evidence_notes=[],
                        recommended_officer_action="Dispatch field water inspection crew.",
                    )
                )
            ]
        ),
    )
    app.dependency_overrides[get_rag_llm_gateway] = lambda: gw

    r_rag = client.post(
        "/api/v1/knowledge/rag-query",
        headers=admin_hdr,
        json={
            "query": "water supply pipeline",
            "top_k": 3,
            "min_relevance_score": 0.05,
            "include_historical_cases": True,
            "historical_top_k": 3,
        },
    )
    assert r_rag.status_code == 200, r_rag.text
    data = r_rag.json()
    assert data["cited_chunk_ids"] == [chunk_id]
    assert len(data["historical_cases"]) >= 1
    assert "[HISTORICAL_CASE" in captured_prompts[0]
