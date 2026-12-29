"""Phase 4.16 tests for Officer Workspace APIs, RBAC, evidence security, pins, and handover."""

from collections.abc import Generator
from datetime import timedelta
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.main import app
from app.models import Grievance, GrievanceAssignment, User, UserRole
from app.ingestion.loader import ingest_datasets

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNTHETIC_DATA_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-phase416-officer-workspace-secret-key!"


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def officer_ws_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase416_officer.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        ingest_datasets(db, SYNTHETIC_DATA_DIR)
        db.commit()

    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "ai_provider", "mock")
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db

    pw_hash = hash_password("StrongOfficerPass!123")
    with session_factory() as db:
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="cit.416@nanded.demo.invalid",
            full_name="Citizen 416",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        officer_d1 = User(
            user_id=str(uuid.uuid4()),
            email="off.d1.416@nanded.demo.invalid",
            full_name="Officer D1",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d2 = User(
            user_id=str(uuid.uuid4()),
            email="off.d2.416@nanded.demo.invalid",
            full_name="Officer D2",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        admin = User(
            user_id=str(uuid.uuid4()),
            email="adm.416@nanded.demo.invalid",
            full_name="Admin 416",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([citizen, officer_d1, officer_d2, admin])
        db.flush()

        now = utc_now()
        g_assigned = Grievance(
            grievance_id=str(uuid.uuid4()),
            citizen_user_id=citizen.user_id,
            idempotency_key="idem-416-assigned",
            idempotency_request_hash="a" * 64,
            category_id="C001",
            department_id="D001",
            title="Main road water pipeline burst",
            complaint_text="Continuous water leakage near ward 5 main junction for two days.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Ward 5",
            citizen_confirmed=True,
            priority="HIGH",
            status="ASSIGNED",
            policy_category="Water Supply",
            policy_subcategory="Pipeline Leak",
            policy_department_id="D001",
            policy_department_name="Water Supply",
            policy_default_priority="HIGH",
            policy_sla_days=3,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_auto_resolution_allowed=False,
            policy_auto_close_allowed=False,
            policy_requires_human_review=True,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Standard routing",
            sla_due_at=now + timedelta(hours=12),
            created_at=now - timedelta(hours=10),
        )
        g_sensitive = Grievance(
            grievance_id=str(uuid.uuid4()),
            citizen_user_id=citizen.user_id,
            idempotency_key="idem-416-sens",
            idempotency_request_hash="b" * 64,
            category_id="C001",
            department_id="D001",
            title="Sensitive harassment complaint",
            complaint_text="Protected sensitive allegation.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Ward 5",
            citizen_confirmed=True,
            priority="CRITICAL",
            status="ASSIGNED",
            policy_category="Water Supply",
            policy_subcategory="Harassment",
            policy_department_id="D001",
            policy_department_name="Water Supply",
            policy_default_priority="CRITICAL",
            policy_sla_days=2,
            policy_sensitive=True,
            policy_identity_hiding=True,
            policy_auto_resolution_allowed=False,
            policy_auto_close_allowed=False,
            policy_requires_human_review=True,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Sensitive routing",
            sla_due_at=now + timedelta(hours=6),
            created_at=now - timedelta(hours=2),
        )
        db.add_all([g_assigned, g_sensitive])
        db.flush()

        db.add_all(
            [
                GrievanceAssignment(
                    grievance_id=g_assigned.grievance_id,
                    officer_user_id=officer_d1.user_id,
                    assigned_by_user_id=admin.user_id,
                    assigned_by_actor_type="ADMIN",
                    department_id="D001",
                    assignment_reason="Test assignment",
                    is_active=True,
                ),
                GrievanceAssignment(
                    grievance_id=g_sensitive.grievance_id,
                    officer_user_id=officer_d1.user_id,
                    assigned_by_user_id=admin.user_id,
                    assigned_by_actor_type="ADMIN",
                    department_id="D001",
                    assignment_reason="Sensitive assignment",
                    is_active=True,
                ),
            ]
        )
        db.commit()

        tokens = {
            "citizen": create_access_token(
                user_id=citizen.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d1": create_access_token(
                user_id=officer_d1.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d2": create_access_token(
                user_id=officer_d2.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "admin": create_access_token(
                user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
        }
        ids = {"assigned": g_assigned.grievance_id, "sensitive": g_sensitive.grievance_id}

    with TestClient(app) as client:
        yield client, tokens, ids

    app.dependency_overrides.clear()
    engine.dispose()


def test_officer_dashboard_ack_notes_evidence_pins_handover_and_rbac(officer_ws_env) -> None:
    client, toks, ids = officer_ws_env
    off_hdr = {"Authorization": f"Bearer {toks['officer_d1']}"}
    other_off_hdr = {"Authorization": f"Bearer {toks['officer_d2']}"}
    cit_hdr = {"Authorization": f"Bearer {toks['citizen']}"}
    gid = ids["assigned"]

    # 1. Dashboard metrics scoped to officer_d1 (non-sensitive only)
    dash = client.get("/api/v1/officer/dashboard", headers=off_hdr)
    assert dash.status_code == 200, dash.text
    d_json = dash.json()
    assert d_json["assigned_total"] == 1
    assert d_json["due_within_24h_count"] == 1
    assert d_json["capacity_status"] == "Not configured"

    # 2. Acknowledge case (duplicate prevented)
    ack1 = client.post(
        f"/api/v1/officer/grievances/{gid}/acknowledge",
        headers=off_hdr,
        json={"note": "Starting field review"},
    )
    assert ack1.status_code == 201, ack1.text
    ack2 = client.post(
        f"/api/v1/officer/grievances/{gid}/acknowledge",
        headers=off_hdr,
        json={"note": "Duplicate"},
    )
    assert ack2.status_code == 409

    # 3. Investigation notes + clarification request
    n_res = client.post(
        f"/api/v1/officer/grievances/{gid}/notes",
        headers=off_hdr,
        json={"note_type": "INTERNAL_NOTE", "content": "Valve leak confirmed at ward 5 junction."},
    )
    assert n_res.status_code == 201, n_res.text
    notes_list = client.get(f"/api/v1/officer/grievances/{gid}/notes", headers=off_hdr)
    assert notes_list.status_code == 200
    assert notes_list.json()["total"] == 1

    # 4. Evidence upload & download + invalid extension check
    bad_up = client.post(
        f"/api/v1/officer/grievances/{gid}/evidence",
        headers=off_hdr,
        files={"file": ("exploit.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_up.status_code == 422

    good_up = client.post(
        f"/api/v1/officer/grievances/{gid}/evidence",
        headers=off_hdr,
        files={"file": ("inspection_note.txt", b"Field inspection report", "text/plain")},
        data={"description": "Initial site check"},
    )
    assert good_up.status_code == 201, good_up.text
    ev_id = good_up.json()["evidence_id"]
    dl = client.get(f"/api/v1/officer/grievances/{gid}/evidence/{ev_id}/download", headers=off_hdr)
    assert dl.status_code == 200
    assert dl.content == b"Field inspection report"

    # 5. Pins persistence
    p1 = client.post(f"/api/v1/officer/pins/{gid}", headers=off_hdr)
    assert p1.status_code == 200 and gid in p1.json()["grievance_ids"]
    p2 = client.delete(f"/api/v1/officer/pins/{gid}", headers=off_hdr)
    assert p2.status_code == 200 and gid not in p2.json()["grievance_ids"]

    # 6. Handover report
    ho = client.get("/api/v1/officer/handover", headers=off_hdr)
    assert ho.status_code == 200
    assert ho.json()["pending_count"] == 1
    assert ho.json()["items"][0]["acknowledged"] is True

    # 7. AI Summary (mock provider)
    ai_sum = client.post(f"/api/v1/officer/grievances/{gid}/ai-summary", headers=off_hdr)
    assert ai_sum.status_code == 200
    assert ai_sum.json()["ai_generated"] is True

    # 8. RBAC: Unassigned officer_d2, citizen, and non-cleared sensitive access blocked
    assert client.get("/api/v1/officer/dashboard").status_code == 401
    assert client.get("/api/v1/officer/dashboard", headers=cit_hdr).status_code == 403
    assert client.get(f"/api/v1/officer/grievances/{gid}/notes", headers=other_off_hdr).status_code == 403
    assert client.get(f"/api/v1/officer/grievances/{gid}/evidence/{ev_id}/download", headers=other_off_hdr).status_code == 403
    assert client.post(f"/api/v1/officer/grievances/{ids['sensitive']}/acknowledge", headers=off_hdr, json={}).status_code == 403
