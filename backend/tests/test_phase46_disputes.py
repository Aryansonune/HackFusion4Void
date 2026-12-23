"""Phase 4.6 Stage 3 tests: citizen dispute, admin adjudication, and SLA escalation lifecycle."""

from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditLog,
    AuditRetentionClass,
    Grievance,
    GrievanceStatus,
    GrievanceStatusHistory,
    SlaEscalation,
    SlaEscalationStatus,
    User,
    UserRole,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase46DisputesJwtSecretKey_WithStrongEntropy_123456"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def disp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase46_disputes.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)

    command.upgrade(_build_alembic_cfg(db_url), "head")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        ingest_datasets(db, dataset_dir=DATASET_DIR)
        db.commit()

    def _override_db():
        with sf() as session:
            yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield client, sf

    app.dependency_overrides.clear()
    engine.dispose()


def _seed_users(sf) -> tuple[dict[str, str], dict[str, str]]:
    pw_hash = hash_password("StrongDispPass!123")
    with sf() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.disp@nanded.demo.invalid",
            full_name="Disp Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        officer = User(
            user_id=str(uuid.uuid4()),
            email="officer.disp@nanded.demo.invalid",
            full_name="Water Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        owner = User(
            user_id=str(uuid.uuid4()),
            email="owner.disp@nanded.demo.invalid",
            full_name="Owner Citizen",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        other_cit = User(
            user_id=str(uuid.uuid4()),
            email="other.disp@nanded.demo.invalid",
            full_name="Other Citizen",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, officer, owner, other_cit])
        db.commit()

        toks = {
            "admin": create_access_token(user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET)[0],
            "officer": create_access_token(user_id=officer.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET)[0],
            "owner": create_access_token(user_id=owner.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET)[0],
            "other_cit": create_access_token(user_id=other_cit.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET)[0],
        }
        ids = {
            "admin": admin.user_id,
            "officer": officer.user_id,
            "owner": owner.user_id,
        }
        return toks, ids


def _submit(client: TestClient, token: str, *, category_id: str = "C004") -> dict:
    resp = client.post(
        "/api/v1/grievances",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"disp-{uuid.uuid4()}"},
        json={
            "category_id": category_id,
            "title": "Drinking water supply disruption",
            "complaint_text": "Pipeline valve closed for three days in Waghala ward.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Waghala Ward 4",
            "confirm_submission": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_dispute_validation_ownership_adjudication_and_escalation_lifecycle(disp_env) -> None:
    client, sf = disp_env
    toks, ids = _seed_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    officer_hdr = {"Authorization": f"Bearer {toks['officer']}"}
    owner_hdr = {"Authorization": f"Bearer {toks['owner']}"}
    other_hdr = {"Authorization": f"Bearer {toks['other_cit']}"}

    g = _submit(client, toks["owner"])
    gid = g["grievance_id"]

    # 1. Cannot dispute while SUBMITTED (invalid lifecycle state -> 409)
    assert client.post(f"/api/v1/grievances/{gid}/dispute", headers=owner_hdr, json={"reason": "Issue still unresolved."}).status_code == 409

    # 2. Dispatch an ACTIVE mock SLA escalation before resolution
    r_esc1 = client.post(f"/api/v1/grievances/{gid}/escalate", headers=officer_hdr)
    assert r_esc1.status_code == 201
    esc1_id = r_esc1.json()["escalation_id"]

    # 3. Assign officer -> transition to RESOLVED -> verify escalation is auto-marked RESOLVED (preserved!)
    assert client.post(
        f"/api/v1/admin/grievances/{gid}/assign",
        headers=admin_hdr,
        json={"department_id": "D002", "officer_user_id": ids["officer"], "assignment_reason": "Assigning water officer."},
    ).status_code == 200
    assert client.post(
        f"/api/v1/officer/grievances/{gid}/transition",
        headers=officer_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Replaced faulty valve in Waghala."},
    ).status_code == 200

    with sf() as db:
        esc1 = db.get(SlaEscalation, esc1_id)
        assert esc1 is not None
        assert esc1.status == SlaEscalationStatus.RESOLVED.value

    # 4. Non-owner, non-citizen, empty/whitespace reason rejected
    assert client.post(f"/api/v1/grievances/{gid}/dispute", headers=other_hdr, json={"reason": "Not my grievance."}).status_code == 404
    assert client.post(f"/api/v1/grievances/{gid}/dispute", headers=officer_hdr, json={"reason": "Officer cannot dispute."}).status_code == 403
    assert client.post(f"/api/v1/grievances/{gid}/dispute", headers=owner_hdr, json={"reason": ""}).status_code == 422
    assert client.post(f"/api/v1/grievances/{gid}/dispute", headers=owner_hdr, json={"reason": "        "}).status_code == 422

    # 5. Owner submits valid dispute -> DISPUTED; duplicate dispute rejected (409)
    r_disp = client.post(
        f"/api/v1/grievances/{gid}/dispute",
        headers=owner_hdr,
        json={"reason": "Water pressure is still low after the valve replacement."},
    )
    assert r_disp.status_code == 200, r_disp.text
    assert r_disp.json()["status"] == GrievanceStatus.DISPUTED.value
    assert client.post(
        f"/api/v1/grievances/{gid}/dispute",
        headers=owner_hdr,
        json={"reason": "Duplicate dispute request."},
    ).status_code == 409

    # 6. Pending dispute is discoverable via existing Admin queue (?status=DISPUTED)
    r_queue = client.get("/api/v1/admin/grievances?status=DISPUTED", headers=admin_hdr)
    assert r_queue.status_code == 200
    assert any(item["grievance_id"] == gid for item in r_queue.json()["items"])

    # 7. Non-admin cannot adjudicate (403)
    assert client.post(
        f"/api/v1/admin/grievances/{gid}/adjudicate",
        headers=officer_hdr,
        json={"action": "REOPEN", "citizen_summary": "Attempted officer adjudication."},
    ).status_code == 403

    # 8. Admin REOPENs dispute -> no auto-escalation dispatched, explicit new escalation now succeeds!
    r_reopen = client.post(
        f"/api/v1/admin/grievances/{gid}/adjudicate",
        headers=admin_hdr,
        json={"action": "REOPEN", "citizen_summary": "Reopening grievance for follow-up inspection."},
    )
    assert r_reopen.status_code == 200, r_reopen.text
    assert r_reopen.json()["status"] == GrievanceStatus.REOPENED.value

    with sf() as db:
        all_escs = list(db.scalars(select(SlaEscalation).where(SlaEscalation.grievance_id == gid)).all())
        assert len(all_escs) == 1  # No automatic re-escalation on reopen!
        assert all_escs[0].status == SlaEscalationStatus.RESOLVED.value

    r_esc2 = client.post(f"/api/v1/grievances/{gid}/escalate", headers=officer_hdr)
    assert r_esc2.status_code == 201
    assert r_esc2.json()["escalation_id"] != esc1_id

    # 9. Admin REJECTs -> resolves second escalation cleanly (history preserved!)
    r_rej = client.post(
        f"/api/v1/admin/grievances/{gid}/adjudicate",
        headers=admin_hdr,
        json={
            "action": "REJECT",
            "citizen_summary": "Closed after second verification found no defect.",
            "rejection_reason": "Second field inspection confirmed normal pressure.",
        },
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == GrievanceStatus.REJECTED.value

    with sf() as db:
        esc2 = db.get(SlaEscalation, r_esc2.json()["escalation_id"])
        assert esc2 is not None
        assert esc2.status == SlaEscalationStatus.RESOLVED.value

        # Original RESOLVED status history row is preserved verbatim
        history = list(
            db.scalars(
                select(GrievanceStatusHistory).where(GrievanceStatusHistory.grievance_id == gid)
            ).all()
        )
        assert any(
            h.to_status == GrievanceStatus.RESOLVED.value
            and h.outcome_summary == "Replaced faulty valve in Waghala."
            for h in history
        )
        assert any(h.to_status == GrievanceStatus.DISPUTED.value for h in history)
        assert any(h.to_status == GrievanceStatus.REOPENED.value for h in history)
        assert any(h.to_status == GrievanceStatus.REJECTED.value for h in history)

        # Verify dispute and adjudication audits received PROTECTED retention
        disp_audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "GRIEVANCE_DISPUTED", AuditLog.resource_id == gid)).all())
        adj_audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "GRIEVANCE_ADJUDICATED", AuditLog.resource_id == gid)).all())
        assert len(disp_audits) >= 1
        assert all(a.retention_class == AuditRetentionClass.PROTECTED.value for a in disp_audits)
        assert len(adj_audits) == 2
        assert all(a.retention_class == AuditRetentionClass.PROTECTED.value for a in adj_audits)

    # 10. Invalid adjudication transition on REJECTED -> REOPEN/CLOSE directly fails (409)
    assert client.post(
        f"/api/v1/admin/grievances/{gid}/adjudicate",
        headers=admin_hdr,
        json={"action": "CLOSE", "citizen_summary": "Cannot close rejected without dispute."},
    ).status_code == 409
