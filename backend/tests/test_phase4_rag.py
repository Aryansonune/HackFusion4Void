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
from app.ai.rag_retrieval import reciprocal_rank_fusion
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

    # Honest diagnostics: pgvector is NOT installed / NOT faked
    diag = client.get("/api/v1/admin/knowledge/diagnostics", headers=admin_hdr).json()
    assert diag["retrieval_mode"] == "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"
    assert diag["pgvector_python_installed"] is False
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
