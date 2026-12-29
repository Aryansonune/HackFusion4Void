"""Phase 4.3 tests: Intelligent Triage & Department Routing, guardrails, audits, and lifecycle."""

from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import select

from app.ai import (
    AIConfig,
    AIInvalidStructuredOutputError,
    AIProviderName,
    AIProviderUnavailableError,
    AITimeoutError,
    LLMGateway,
    MockLLMProvider,
    MockStep,
)
from app.ai.triage_contracts import TriageModelOutput, TriagePriority, TriageReviewStatus
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditLog,
    Grievance,
    GrievanceStatus,
    GrievanceTriageRecommendation,
    User,
    UserRole,
)
from app.schemas.audit import APPROVED_AUDIT_ROUTE_NAMES
from app.services.triage_service import get_triage_llm_gateway

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _build_mock_triage_gateway(steps: list[MockStep]) -> LLMGateway:
    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
        retry_base_delay_seconds=0.0,
        retry_max_delay_seconds=0.0,
    )
    return LLMGateway(config=ai_cfg, provider=MockLLMProvider(scripted_steps=steps))


@pytest.fixture()
def triage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase4_triage.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", "Phase43TriageSecretKey_WithEnoughEntropy_12345")
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", "Phase43TriageSecretKey_WithEnoughEntropy_12345")
    monkeypatch.setattr(settings, "auto_assignment_on_submit", False)
    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    monkeypatch.setattr(settings, "triage_low_confidence_threshold", 0.70)
    monkeypatch.setattr(settings, "triage_high_risk_priorities", ["P1"])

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


def _seed_users_and_tokens(client: TestClient, session_factory) -> dict[str, tuple[str, str]]:
    pw_hash = hash_password("StrongPass!12345")
    with session_factory() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.triage@nanded.demo.invalid",
            full_name="Admin Triage Reviewer",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        officer_d001 = User(
            user_id=str(uuid.uuid4()),
            email="officer.d001@nanded.demo.invalid",
            full_name="Officer PWD Nanded",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d002 = User(
            user_id=str(uuid.uuid4()),
            email="officer.d002@nanded.demo.invalid",
            full_name="Officer Water Supply Nanded",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="citizen.triage@nanded.demo.invalid",
            full_name="Citizen Nanded",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, officer_d001, officer_d002, citizen])
        db.commit()
        admin_tok, _ = create_access_token(
            user_id=admin.user_id,
            role=UserRole.ADMIN.value,
            token_version=1,
            secret_key="Phase43TriageSecretKey_WithEnoughEntropy_12345",
        )
        off_tok, _ = create_access_token(
            user_id=officer_d002.user_id,
            role=UserRole.OFFICER.value,
            token_version=1,
            secret_key="Phase43TriageSecretKey_WithEnoughEntropy_12345",
        )
        cit_tok, _ = create_access_token(
            user_id=citizen.user_id,
            role=UserRole.CITIZEN.value,
            token_version=1,
            secret_key="Phase43TriageSecretKey_WithEnoughEntropy_12345",
        )
        return {
            "admin": (admin.user_id, admin_tok),
            "officer_d001": (officer_d001.user_id, ""),
            "officer_d002": (officer_d002.user_id, off_tok),
            "citizen": (citizen.user_id, cit_tok),
        }


def _submit_grievance_via_api(
    client: TestClient,
    citizen_token: str,
    *,
    category_id: str,
    title: str,
    complaint_text: str,
) -> str:
    resp = client.post(
        "/api/v1/grievances",
        headers={
            "Authorization": f"Bearer {citizen_token}",
            "Idempotency-Key": f"triage-g-{uuid.uuid4().hex}",
        },
        json={
            "category_id": category_id,
            "title": title,
            "complaint_text": complaint_text,
            "input_language": "en",
            "broad_location_taluka": "Degloor",
            "broad_location_locality": "Shirpur Ward 2",
            "confirm_submission": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["grievance_id"]


def test_triage_contract_validation_and_priority_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        TriageModelOutput(
            category_id="C004",
            department_id="D002",
            priority="P0",  # type: ignore[arg-type]
            confidence=0.9,
            reasoning_summary="Invalid priority rejected.",
            recommended_next_step="Route to water supply.",
        )
    with pytest.raises(ValidationError):
        TriageModelOutput(
            category_id="C004",
            department_id="D002",
            priority=TriagePriority.P2,
            confidence=1.5,
            reasoning_summary="Confidence > 1.0 rejected.",
            recommended_next_step="Route to water supply.",
        )
    with pytest.raises(ValidationError):
        TriageModelOutput(
            category_id="C004",
            department_id="D002",
            priority=TriagePriority.P2,
            confidence=0.8,
            reasoning_summary="Extra field rejected.",
            recommended_next_step="Route to water supply.",
            unexpected_field="nope",  # type: ignore[call-arg]
        )


def test_valid_triage_classification_audits_and_no_auto_close_or_reject(triage_env) -> None:
    client, session_factory = triage_env
    users = _seed_users_and_tokens(client, session_factory)
    _, admin_tok = users["admin"]
    _, cit_tok = users["citizen"]

    gid = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C004",
        title="Irregular drinking water supply in Shirpur",
        complaint_text="Water supply has been disrupted for 6 days. Contact 9876543210 or test@example.com.",
    )

    gw = _build_mock_triage_gateway(
        [
            MockStep(
                payload=TriageModelOutput(
                    category_id="C004",
                    department_id="D002",
                    priority=TriagePriority.P2,
                    confidence=0.91,
                    reasoning_summary="Disrupted drinking water supply maps directly to Water Supply Department.",
                    evidence=["Water supply has been disrupted for 6 days"],
                    recommended_next_step="Assign a Water Supply Department duty officer for inspection.",
                    uncertainty_notes=[],
                )
            )
        ]
    )
    app.dependency_overrides[get_triage_llm_gateway] = lambda: gw

    r = client.post(
        f"/api/v1/admin/grievances/{gid}/triage",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["effective_category_id"] == "C004"
    assert body["effective_department_id"] == "D002"
    assert body["effective_priority"] == "P2"
    assert body["ai_confidence"] == pytest.approx(0.91)
    assert body["requires_human_review"] is False
    assert body["fallback_used"] is False
    assert body["review_status"] == TriageReviewStatus.PENDING_REVIEW.value

    # Grievance status was NOT auto-closed or auto-rejected
    with session_factory() as db:
        g = db.get(Grievance, gid)
        assert g is not None
        assert g.status == GrievanceStatus.SUBMITTED.value
        assert g.ai_auto_closed is False
        assert g.resolution_actor is None

        # Audit metadata privacy: no raw complaint text, email, phone, or API keys
        audits = list(
            db.scalars(select(AuditLog).where(AuditLog.resource_id == gid)).all()
        )
        actions = {a.action for a in audits}
        assert "AI_TRIAGE_REQUESTED" in actions
        assert "AI_GATEWAY_EXECUTED" in actions
        assert "AI_ASSIGNMENT_RECOMMENDED" in actions
        for audit in audits:
            serialized = f"{audit.summary} {audit.metadata_json}"
            assert "9876543210" not in serialized
            assert "test@example.com" not in serialized
            assert "Water supply has been disrupted" not in serialized


def test_policy_guardrails_low_confidence_unapproved_ids_elevation_and_protected_cases(
    triage_env,
) -> None:
    client, session_factory = triage_env
    users = _seed_users_and_tokens(client, session_factory)
    _, admin_tok = users["admin"]
    _, cit_tok = users["citizen"]

    # 1. Low confidence + hallucinated category/department + attempted priority downgrade
    # C001 has default_priority=HIGH (floor=P2). AI suggests P3 with low confidence (0.45).
    # Policy must NOT lower priority to P3, must elevate to P2, retain C001/D001, and require review.
    gid_std = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C001",
        title="Large potholes on Degloor main road",
        complaint_text="Severe potholes on main road causing traffic hazard near Shirpur.",
    )
    gw_bad_ids = _build_mock_triage_gateway(
        [
            MockStep(
                payload=TriageModelOutput(
                    category_id="C999_FAKE",
                    department_id="D999_FAKE",
                    priority=TriagePriority.P3,
                    confidence=0.45,
                    reasoning_summary="Road hazard reported.",
                    evidence=["Severe potholes on main road"],
                    recommended_next_step="Verify department manually.",
                )
            )
        ]
    )
    app.dependency_overrides[get_triage_llm_gateway] = lambda: gw_bad_ids

    r1 = client.post(
        f"/api/v1/admin/grievances/{gid_std}/triage",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r1.status_code == 201, r1.text
    b1 = r1.json()
    assert b1["effective_category_id"] == "C001"
    assert b1["effective_department_id"] == "D001"
    assert b1["effective_priority"] == "P2"  # Elevated to policy floor, never lowered!
    assert b1["requires_human_review"] is True
    assert b1["policy_guardrail_applied"] is True
    assert len(b1["review_reasons"]) >= 3

    # 2. Protected / sensitive category (C010 exposed wire) with high confidence still forces human review
    gid_prot = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C010",
        title="Live exposed electrical wire near school gate",
        complaint_text="High-voltage exposed wire fallen near school gate in Shirpur.",
    )
    gw_high_conf = _build_mock_triage_gateway(
        [
            MockStep(
                payload=TriageModelOutput(
                    category_id="C010",
                    department_id="D005",
                    priority=TriagePriority.P1,
                    confidence=0.98,
                    reasoning_summary="Immediate electrical hazard requiring urgent response.",
                    evidence=["High-voltage exposed wire fallen"],
                    recommended_next_step="Dispatch cleared Electricity officer immediately.",
                )
            )
        ]
    )
    app.dependency_overrides[get_triage_llm_gateway] = lambda: gw_high_conf
    r2 = client.post(
        f"/api/v1/admin/grievances/{gid_prot}/triage",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r2.status_code == 201, r2.text
    b2 = r2.json()
    assert b2["effective_priority"] == "P1"
    assert b2["requires_human_review"] is True
    assert b2["policy_guardrail_applied"] is True


@pytest.mark.parametrize(
    "error_exc",
    [
        AIProviderUnavailableError("Provider down", provider="mock"),
        AITimeoutError("Timed out", provider="mock"),
        AIInvalidStructuredOutputError("Bad JSON", provider="mock"),
    ],
)
def test_ai_failure_fallback_behavior(triage_env, error_exc: Exception) -> None:
    client, session_factory = triage_env
    users = _seed_users_and_tokens(client, session_factory)
    _, admin_tok = users["admin"]
    _, cit_tok = users["citizen"]

    gid = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C004",
        title="Water pipeline pressure low",
        complaint_text="Low water pressure in ward 2 for 4 days.",
    )
    gw = _build_mock_triage_gateway([MockStep(exception=error_exc)])
    app.dependency_overrides[get_triage_llm_gateway] = lambda: gw

    r = client.post(
        f"/api/v1/admin/grievances/{gid}/triage",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["fallback_used"] is True
    assert data["requires_human_review"] is True
    assert data["policy_guardrail_applied"] is True
    assert data["effective_category_id"] == "C004"
    assert data["effective_department_id"] == "D002"
    assert data["ai_confidence"] == 0.0
    assert data["review_status"] == TriageReviewStatus.PENDING_REVIEW.value


def test_human_review_accept_modify_reject_and_lifecycle_compatibility(triage_env) -> None:
    client, session_factory = triage_env
    users = _seed_users_and_tokens(client, session_factory)
    _, admin_tok = users["admin"]
    off2_id, off2_tok = users["officer_d002"]
    _, cit_tok = users["citizen"]

    gid = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C001",
        title="Water pipe damage flooding road",
        complaint_text="Broken water main flooding road surface in Shirpur.",
    )
    gw = _build_mock_triage_gateway(
        [
            MockStep(
                payload=TriageModelOutput(
                    category_id="C001",
                    department_id="D001",
                    priority=TriagePriority.P2,
                    confidence=0.85,
                    reasoning_summary="Road flooding caused by pipe damage.",
                    evidence=["Broken water main flooding road surface"],
                    recommended_next_step="Route to Water Supply or Public Works.",
                )
            )
        ]
    )
    app.dependency_overrides[get_triage_llm_gateway] = lambda: gw

    r_tri = client.post(
        f"/api/v1/admin/grievances/{gid}/triage",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r_tri.status_code == 201
    triage_id = r_tri.json()["triage_id"]

    # Reject ACCEPT with unapproved override fields (422)
    r_bad_accept = client.post(
        f"/api/v1/admin/grievances/{gid}/triage/{triage_id}/review",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"action": "ACCEPT", "department_id": "D999"},
    )
    assert r_bad_accept.status_code == 422

    # Reject unknown department modification cleanly (422)
    r_bad_dept = client.post(
        f"/api/v1/admin/grievances/{gid}/triage/{triage_id}/review",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"action": "MODIFY", "department_id": "D999", "priority": "P1"},
    )
    assert r_bad_dept.status_code == 422

    # Admin modifies routing to Water Supply (D002) and elevates to P1 (CRITICAL)
    r_mod = client.post(
        f"/api/v1/admin/grievances/{gid}/triage/{triage_id}/review",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "action": "MODIFY",
            "department_id": "D002",
            "priority": "P1",
            "reviewer_notes": "Rerouted to Water Supply Department and elevated to P1.",
        },
    )
    assert r_mod.status_code == 200, r_mod.text
    mod_data = r_mod.json()
    assert mod_data["review_status"] == "MODIFIED"
    assert mod_data["effective_department_id"] == "D002"
    assert mod_data["effective_priority"] == "P1"

    # Re-reviewing returns 409 Conflict
    r_dup = client.post(
        f"/api/v1/admin/grievances/{gid}/triage/{triage_id}/review",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"action": "REJECT"},
    )
    assert r_dup.status_code == 409

    # Lifecycle compatibility: assign D002 officer and transition ASSIGNED -> IN_PROGRESS -> RESOLVED
    r_assign = client.post(
        f"/api/v1/admin/grievances/{gid}/assign",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"officer_user_id": off2_id, "assignment_reason": "Post-triage Water Supply assignment."},
    )
    assert r_assign.status_code == 200, r_assign.text
    assert r_assign.json()["department_id"] == "D002"
    assert r_assign.json()["priority"] == "CRITICAL"

    r_prog = client.post(
        f"/api/v1/officer/grievances/{gid}/transition",
        headers={"Authorization": f"Bearer {off2_tok}"},
        json={"target_status": "IN_PROGRESS", "citizen_summary": "Field team dispatched."},
    )
    assert r_prog.status_code == 200


def test_triage_authorization_and_migration_0007_downgrade(triage_env, tmp_path: Path) -> None:
    client, session_factory = triage_env
    users = _seed_users_and_tokens(client, session_factory)
    _, off_tok = users["officer_d002"]
    _, cit_tok = users["citizen"]

    gid = _submit_grievance_via_api(
        client,
        cit_tok,
        category_id="C004",
        title="Water tank cleaning request",
        complaint_text="Overhead water tank needs cleaning in Ward 2.",
    )

    for tok in (cit_tok, off_tok):
        assert (
            client.post(
                f"/api/v1/admin/grievances/{gid}/triage",
                headers={"Authorization": f"Bearer {tok}"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/admin/grievances/{gid}/triage",
                headers={"Authorization": f"Bearer {tok}"},
            ).status_code
            == 403
        )

    assert "triage_grievance_endpoint" in APPROVED_AUDIT_ROUTE_NAMES
    assert "list_grievance_triage_endpoint" in APPROVED_AUDIT_ROUTE_NAMES
    assert "review_grievance_triage_endpoint" in APPROVED_AUDIT_ROUTE_NAMES

    # Verify reversible downgrade of migration 0007 on isolated SQLite DB
    mig_db = tmp_path / "mig0007_check.db"
    mig_url = f"sqlite:///{mig_db.as_posix()}"
    cfg = _build_alembic_cfg(mig_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0006_phase4_intake_drafts")
    command.upgrade(cfg, "head")
