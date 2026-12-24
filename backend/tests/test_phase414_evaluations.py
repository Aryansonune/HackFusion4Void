"""Phase 4.14 tests: AI Evaluation & Observability harness, metrics, RBAC, privacy & Langfuse isolation."""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.ai.evals import harness as eval_harness
from app.ai.evals.dataset import DATASET_VERSION, SYNTHETIC_EVAL_CASES, validate_eval_dataset
from app.ai.observability import LangfuseTelemetrySink, build_langfuse_config
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditLog,
    Grievance,
    GrievanceStatus,
    User,
    UserRole,
)
from app.schemas.evaluation import EvaluationRunReport

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase414EvaluationJwtSecretKey_StrongEntropy_12345"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def eval_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase414_eval.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    eval_store = tmp_path / "eval_store"
    eval_store.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(eval_harness, "DEFAULT_EVAL_STORE_DIR", eval_store)

    command.upgrade(_build_alembic_cfg(db_url), "head")
    engine = create_db_engine(db_url)
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as db:
        ingest_datasets(db, DATASET_DIR)
        now = utc_now()
        cit = User(
            user_id="u-cit-414",
            email="cit414@example.com",
            password_hash=hash_password("CitizenPass#123"),
            full_name="Citizen Eval",
            role=UserRole.CITIZEN,
            is_active=True,
            token_version=1,
        )
        off = User(
            user_id="u-off-414",
            email="off414@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Officer Eval",
            role=UserRole.OFFICER,
            department_id="D002",
            is_active=True,
            token_version=1,
        )
        adm = User(
            user_id="u-adm-414",
            email="adm414@example.com",
            password_hash=hash_password("AdminPass#123"),
            full_name="Admin Eval",
            role=UserRole.ADMIN,
            is_active=True,
            token_version=1,
        )
        db.add_all([cit, off, adm])
        db.flush()
        db.add(
            Grievance(
                grievance_id="00000000-0000-0000-0000-000000004141",
                citizen_user_id="u-cit-414",
                title="Pre-existing synthetic grievance",
                complaint_text="Must never be mutated by evaluation runs.",
                input_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Ward 4",
                citizen_confirmed=True,
                category_id="C004",
                department_id="D002",
                policy_category="Water Supply",
                policy_subcategory="Irregular Supply",
                policy_department_id="D002",
                policy_department_name="Water Supply Department",
                policy_sla_days=5,
                policy_sensitive=False,
                policy_identity_hiding=False,
                policy_default_priority="P2",
                policy_routing_mode="STANDARD_ELIGIBLE",
                policy_note="Standard SLA.",
                policy_requires_human_review=False,
                policy_auto_resolution_allowed=False,
                policy_auto_close_allowed=False,
                status=GrievanceStatus.SUBMITTED.value,
                priority="MEDIUM",
                sla_due_at=now + timedelta(days=5),
                idempotency_key="eval-g-001",
                idempotency_request_hash="0" * 64,
            )
        )
        db.commit()

    def _override_get_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)

    cit_tok = create_access_token(
        user_id="u-cit-414", role=UserRole.CITIZEN, token_version=1, secret_key=TEST_JWT_SECRET
    )[0]
    off_tok = create_access_token(
        user_id="u-off-414", role=UserRole.OFFICER, token_version=1, secret_key=TEST_JWT_SECRET
    )[0]
    adm_tok = create_access_token(
        user_id="u-adm-414", role=UserRole.ADMIN, token_version=1, secret_key=TEST_JWT_SECRET
    )[0]

    try:
        yield {
            "client": client,
            "SessionLocal": SessionLocal,
            "eval_store": eval_store,
            "cit_tok": cit_tok,
            "off_tok": off_tok,
            "adm_tok": adm_tok,
        }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_eval_dataset_integrity_and_coverage():
    validate_eval_dataset(SYNTHETIC_EVAL_CASES)
    assert DATASET_VERSION == "4.14.0-synthetic-v1"
    assert len(SYNTHETIC_EVAL_CASES) == 15
    languages = {c.language for c in SYNTHETIC_EVAL_CASES}
    assert {"en", "hi", "mr"}.issubset(languages)
    scenarios = {c.scenario_type for c in SYNTHETIC_EVAL_CASES}
    assert {
        "expired_sop_exclusion",
        "unauthorized_department_exclusion",
        "prompt_injection_attempt",
        "invalid_structured_output_guard",
        "insufficient_evidence",
    }.issubset(scenarios)


def test_rbac_enforcement_and_live_gemini_restriction(eval_env):
    client = eval_env["client"]
    cit_tok = eval_env["cit_tok"]
    off_tok = eval_env["off_tok"]

    # CITIZEN forbidden on all evaluation & observability endpoints
    r1 = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "mock"},
        headers={"Authorization": f"Bearer {cit_tok}"},
    )
    assert r1.status_code == 403

    r2 = client.get(
        "/api/v1/observability/summary",
        headers={"Authorization": f"Bearer {cit_tok}"},
    )
    assert r2.status_code == 403

    # OFFICER cannot run live Gemini evaluations (ADMIN-only)
    r3 = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "gemini", "max_cases": 1},
        headers={"Authorization": f"Bearer {off_tok}"},
    )
    assert r3.status_code == 403


def test_deterministic_eval_run_no_grievance_mutation_and_exports(eval_env):
    client = eval_env["client"]
    adm_tok = eval_env["adm_tok"]
    SessionLocal = eval_env["SessionLocal"]

    with SessionLocal() as db:
        before_count = db.scalar(select(func.count(Grievance.grievance_id)))

    resp = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "mock", "max_cases": 15},
        headers={
            "Authorization": f"Bearer {adm_tok}",
            "Idempotency-Key": "eval-idem-001",
        },
    )
    assert resp.status_code == 200, resp.text
    report = EvaluationRunReport(**resp.json())
    assert report.provider == "mock"
    assert report.total_cases == 15
    assert report.failed_count == 0
    assert report.passed_count == 14
    assert report.warning_count == 1
    assert len(report.recommendation_metrics) >= 3
    assert len(report.rag_metrics) >= 3

    # Idempotency returns identical run_id without duplicating artifacts
    resp_dup = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "mock", "max_cases": 15},
        headers={
            "Authorization": f"Bearer {adm_tok}",
            "Idempotency-Key": "eval-idem-001",
        },
    )
    assert resp_dup.status_code == 200
    assert resp_dup.json()["run_id"] == report.run_id

    # Grievance table untouched
    with SessionLocal() as db:
        after_count = db.scalar(select(func.count(Grievance.grievance_id)))
        assert after_count == before_count
        # Audit log recorded without raw PII
        audit_rows = db.scalars(
            select(AuditLog).where(AuditLog.action == "EVALUATION_RUN_EXECUTED")
        ).all()
        assert len(audit_rows) == 1
        assert "9876543210" not in (audit_rows[0].metadata_json or "")

    # List, detail, JSON export, Markdown export
    list_resp = client.get("/api/v1/evaluations/runs", headers={"Authorization": f"Bearer {adm_tok}"})
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    md_resp = client.get(
        f"/api/v1/evaluations/runs/{report.run_id}/export?fmt=markdown",
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert md_resp.status_code == 200
    assert "# AI Evaluation Report" in md_resp.text


def test_comparison_compatibility_and_regression_detection(eval_env):
    client = eval_env["client"]
    adm_tok = eval_env["adm_tok"]

    r1 = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "mock", "max_cases": 5},
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert r1.status_code == 200
    base_id = r1.json()["run_id"]

    # Compatible second run
    r2 = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "mock", "max_cases": 5, "baseline_run_id": base_id},
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert r2.status_code == 200
    comp = r2.json()["comparison"]
    assert comp["compatible"] is True
    assert comp["compatibility_status"] == "COMPATIBLE"
    assert comp["regression_detected"] is False

    # Synthesize a regressed report and compare against base_id
    curr = EvaluationRunReport(**r2.json())
    curr_regressed = curr.model_copy(
        update={
            "recommendation_metrics": [
                m.model_copy(update={"value": 0.2}) if m.name == "schema_validity_rate" else m
                for m in curr.recommendation_metrics
            ]
        }
    )
    base = EvaluationRunReport(**r1.json())
    reg_comp = eval_harness.compare_evaluation_runs(curr_regressed, base)
    assert reg_comp.regression_detected is True
    assert "schema_validity_rate" in reg_comp.regressed_metrics

    # Incompatible dataset version comparison
    curr_other = curr.model_copy(update={"dataset_version": "4.14.0-other-v0"})
    incomp = eval_harness.compare_evaluation_runs(curr_other, base)
    assert incomp.compatible is False
    assert incomp.compatibility_status == "INCOMPATIBLE"


def test_admin_live_gemini_mode_mocked_and_bounded(eval_env, monkeypatch: pytest.MonkeyPatch):
    from app.ai import gateway as ai_gateway
    from app.ai.config import AIConfig
    from app.ai.contracts import AIProviderName, ProviderStructuredResult, TokenUsage

    client = eval_env["client"]
    adm_tok = eval_env["adm_tok"]

    # Stub GeminiLLMProvider & build_ai_config so no real network call is made
    fake_cfg = AIConfig(
        provider=AIProviderName.GEMINI,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        gemini_api_key="fake-key",
        max_retries=0,
    )
    monkeypatch.setattr(eval_harness, "build_ai_config", lambda _s=None: fake_cfg)

    class _FakeGeminiProvider:
        provider_name = AIProviderName.GEMINI

        def __init__(self, *, api_key=None):
            self.api_key = api_key

        def generate_structured(self, request, *, model_name, timeout_seconds, **kwargs):
            parsed = request.output_model(
                summary="Inspect pipeline",
                recommended_actions=["Inspect main supply line"],
                cited_chunk_ids=["WATER-01"],
                confidence=0.85,
                insufficient_evidence=False,
                evidence_gap_note="",
            )
            return ProviderStructuredResult(
                parsed_output=parsed,
                model_name=model_name,
                token_usage=TokenUsage(prompt_tokens=20, completion_tokens=22, total_tokens=42),
            )

    monkeypatch.setattr(ai_gateway, "GeminiLLMProvider", _FakeGeminiProvider)

    # Even if max_cases=10 is requested in gemini mode, harness caps at MAX_LIVE_GEMINI_EVAL_CASES (3)
    resp = client.post(
        "/api/v1/evaluations/runs",
        json={"mode": "gemini", "max_cases": 10},
        headers={"Authorization": f"Bearer {adm_tok}"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["provider"] == "gemini"
    assert data["total_cases"] <= eval_harness.MAX_LIVE_GEMINI_EVAL_CASES


def test_observability_summary_and_langfuse_isolation(eval_env, monkeypatch: pytest.MonkeyPatch):
    client = eval_env["client"]
    off_tok = eval_env["off_tok"]

    # Langfuse disabled by default -> sink is inactive and never crashes
    cfg = build_langfuse_config(settings)
    assert cfg.enabled is False
    assert LangfuseTelemetrySink(cfg).is_active is False

    # Even when Langfuse is enabled in config without keys/package, sink stays isolated
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    cfg_on = build_langfuse_config(settings)
    assert LangfuseTelemetrySink(cfg_on).is_active is False

    resp = client.get(
        "/api/v1/observability/summary",
        headers={"Authorization": f"Bearer {off_tok}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "privacy_guarantees" in body
    assert body["langfuse_configured"] is False
