"""Phase 4.17 Autonomous Officer Assignment, Policy Gates, Cross-Dept Sub-Tasking & Radar tests."""

from collections.abc import Generator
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
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import OfficerRoutingProfile, User, UserRole

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNTHETIC_DATA_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-phase417-autonomous-routing-secret!"


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _auth(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.user_id,
        role=user.role,
        token_version=user.token_version,
        secret_key=TEST_JWT_SECRET,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def routing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase417_routing.db"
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
    pw_hash = hash_password("StrongTestPass!123")
    with session_factory() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.417@nanded.demo.invalid",
            full_name="Admin 417",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="cit.417@nanded.demo.invalid",
            full_name="Citizen 417",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, citizen])
        db.commit()
        db.refresh(admin)
        db.refresh(citizen)

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "session_factory": session_factory,
                "admin": admin,
                "citizen": citizen,
            }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _submit_grievance(
    client: TestClient,
    citizen: User,
    *,
    category_id: str = "C003",
    title: str = "Water pipeline leakage near main road",
    complaint_text: str = "Continuous water leakage flooding the street near Ward 4.",
    taluka: str = "Nanded",
    locality: str = "Ward 4",
) -> dict:
    resp = client.post(
        "/api/v1/grievances",
        headers={
            **_auth(citizen),
            "Idempotency-Key": str(uuid.uuid4()),
        },
        json={
            "category_id": category_id,
            "title": title,
            "complaint_text": complaint_text,
            "input_language": "en",
            "broad_location_taluka": taluka,
            "broad_location_locality": locality,
            "confirm_submission": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_autonomous_assignment_picks_eligible_officer_and_records_score_card(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    citizen: User = routing_env["citizen"]
    sf = routing_env["session_factory"]

    pw_hash = hash_password("StrongTestPass!123")
    with sf() as db:
        off1 = User(
            user_id=str(uuid.uuid4()),
            email="d002.off1@test.local",
            full_name="Officer One",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            is_active=True,
            token_version=1,
        )
        off2 = User(
            user_id=str(uuid.uuid4()),
            email="d002.off2@test.local",
            full_name="Officer Two",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            is_active=True,
            token_version=1,
        )
        db.add_all([off1, off2])
        db.flush()
        db.add(
            OfficerRoutingProfile(
                user_id=off2.user_id,
                is_available=True,
                is_designated_duty_officer=True,
                skills_json=[],
            )
        )
        db.commit()
        db.refresh(off2)

    g = _submit_grievance(client, citizen)
    assert g["status"] == "ASSIGNED"
    assert g["department_id"] == "D002"

    # Officer Two sees the case immediately without manual Admin dispatch
    off_list = client.get("/api/v1/officer/grievances", headers=_auth(off2))
    assert off_list.status_code == 200
    assert any(item["grievance_id"] == g["grievance_id"] for item in off_list.json()["items"])

    # Score Card + Pipeline Stepper available
    dec_resp = client.get(f"/api/v1/routing/decisions/{g['grievance_id']}", headers=_auth(admin))
    assert dec_resp.status_code == 200
    dec = dec_resp.json()["decision"]
    assert dec["actor_type"] == "AI_SYSTEM"
    assert dec["execution_result"] == "ASSIGNED"
    assert dec["selected_officer_user_id"] == off2.user_id
    assert len(dec["eligible_candidates"]) == 2
    assert len(dec["pipeline_trace"]) >= 5

    # Officer notification created
    notifs = client.get("/api/v1/routing/notifications", headers=_auth(off2))
    assert notifs.status_code == 200
    assert notifs.json()["unread_count"] >= 1


def test_sensitive_grievance_excludes_non_cleared_officer_and_creates_exception(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    citizen: User = routing_env["citizen"]
    sf = routing_env["session_factory"]

    with sf() as db:
        db.add(
            User(
                user_id=str(uuid.uuid4()),
                email="d005.noclear@test.local",
                full_name="Unclear Officer",
                password_hash=hash_password("StrongTestPass!123"),
                role=UserRole.OFFICER.value,
                department_id="D005",
                can_handle_sensitive=False,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()

    g = _submit_grievance(
        client,
        citizen,
        category_id="C010",
        title="Exposed electrical wire near school",
        complaint_text="Live exposed wire sparking near primary school gate.",
    )
    assert g["status"] == "UNDER_HUMAN_REVIEW"

    dec = client.get(f"/api/v1/routing/decisions/{g['grievance_id']}", headers=_auth(admin)).json()["decision"]
    assert dec["execution_result"] == "UNASSIGNED_EXCEPTION"
    assert dec["selected_officer_user_id"] is None
    assert dec["ineligible_candidates"][0]["reasons"] == ["MISSING_SENSITIVE_CLEARANCE"]

    ex_resp = client.get("/api/v1/routing/exceptions?status=OPEN", headers=_auth(admin))
    assert ex_resp.status_code == 200
    assert any(
        e["grievance_id"] == g["grievance_id"] and e["reason_code"] == "NO_SENSITIVE_CLEARED_OFFICER"
        for e in ex_resp.json()["items"]
    )


def test_no_officer_creates_exception_and_retry_succeeds_after_provisioning(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    citizen: User = routing_env["citizen"]
    sf = routing_env["session_factory"]

    g = _submit_grievance(
        client,
        citizen,
        category_id="C001",
        title="Large potholes on main highway",
        complaint_text="Deep potholes causing traffic accidents.",
    )
    assert g["status"] == "SUBMITTED"

    ex_items = client.get("/api/v1/routing/exceptions?status=OPEN", headers=_auth(admin)).json()["items"]
    exc = next(e for e in ex_items if e["grievance_id"] == g["grievance_id"])
    assert exc["reason_code"] == "NO_ACTIVE_OFFICER"

    with sf() as db:
        d001_off = User(
            user_id=str(uuid.uuid4()),
            email="d001.off@test.local",
            full_name="PWD Duty Officer",
            password_hash=hash_password("StrongTestPass!123"),
            role=UserRole.OFFICER.value,
            department_id="D001",
            is_active=True,
            token_version=1,
        )
        db.add(d001_off)
        db.commit()
        db.refresh(d001_off)

    retry = client.post(f"/api/v1/routing/exceptions/{exc['exception_id']}/retry", headers=_auth(admin))
    assert retry.status_code == 200, retry.text
    assert retry.json()["decision"]["execution_result"] == "ASSIGNED"
    assert retry.json()["decision"]["selected_officer_user_id"] == d001_off.user_id


def test_cross_department_dual_issue_creates_subtask_and_radar(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    citizen: User = routing_env["citizen"]
    sf = routing_env["session_factory"]

    with sf() as db:
        db.add(
            User(
                user_id=str(uuid.uuid4()),
                email="d005.cleared@test.local",
                full_name="Cleared Elec Officer",
                password_hash=hash_password("StrongTestPass!123"),
                role=UserRole.OFFICER.value,
                department_id="D005",
                can_handle_sensitive=True,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()

    g = _submit_grievance(
        client,
        citizen,
        category_id="C003",
        title="Leaking water pipe near exposed electrical wire",
        complaint_text="Water pipeline leaking directly onto an exposed wire where children walk.",
        taluka="Nanded",
        locality="Shivaji Nagar",
    )
    assert g["department_id"] == "D005"

    detail = client.get(f"/api/v1/routing/decisions/{g['grievance_id']}", headers=_auth(admin)).json()
    assert detail["decision"]["secondary_department_id"] == "D002"
    assert len(detail["cross_department_tasks"]) == 1
    assert detail["cross_department_tasks"][0]["secondary_department_id"] == "D002"

    radar = client.get("/api/v1/routing/radar", headers=_auth(admin))
    assert radar.status_code == 200
    assert any(h["locality"] == "Shivaji Nagar" for h in radar.json()["hotspots"])
