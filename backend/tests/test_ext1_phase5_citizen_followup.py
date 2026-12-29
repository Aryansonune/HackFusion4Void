"""Phase 5 tests for citizen missing-information follow-up workflow."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditAction,
    AuditLog,
    Grievance,
    GrievancePolicyReconciliation,
    GrievancePolicyState,
    User,
    UserRole,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-ext1-phase5-followup-secret-32b!"
OFFICIAL_ZIP_EXTRACTED = Path(
    r"C:\Users\DELL\.gemini\antigravity\brain\2a0374b9-e457-4eda-970f-0759ff3cd622\scratch\policy_updates_extracted"
)


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _load_official_folder(folder: Path) -> dict[str, bytes]:
    return {
        "department_directory": (folder / "department_directory.csv").read_bytes(),
        "fields": (folder / "fields.csv").read_bytes(),
        "grievance_category_master": (folder / "grievance_category_master.csv").read_bytes(),
        "local_rules": (folder / "local_rules.csv").read_bytes(),
    }


@pytest.fixture()
def phase5_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase5_followup.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)

    command.upgrade(cfg, "0019_phase418_refresh_tokens")
    engine = create_db_engine(db_url)
    with create_session_factory(engine)() as db:
        ingest_datasets(db, DATASET_DIR)
        db.commit()
    engine.dispose()

    command.upgrade(cfg, "head")
    engine2 = create_db_engine(db_url)
    sf2 = create_session_factory(engine2)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with sf2() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, sf2
    finally:
        client.close()
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine2.dispose()


def _create_user_and_login(client: TestClient, sf, *, email: str, role: UserRole) -> str:
    password = "StrongTestPassword!123"
    with sf() as db:
        u = User(
            email=email,
            full_name=f"User {role.value}",
            password_hash=hash_password(password),
            role=role.value,
            department_id="D001" if role == UserRole.OFFICER else None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(u)
        db.commit()
        uid = u.user_id
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return uid


def test_partial_complete_followup_stored_version_idempotency_and_privacy(phase5_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase5_env
    with sf() as db:
        admin = User(
            email="admin-p5@example.invalid",
            full_name="Admin P5",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        db.add(admin)
        db.commit()
        admin_id = admin.user_id
        for ver in ("V2", "V3", "V4"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            assert (
                import_policy_snapshot(
                    db,
                    version_code=ver,
                    department_directory_bytes=d["department_directory"],
                    fields_bytes=d["fields"],
                    category_master_bytes=d["grievance_category_master"],
                    local_rules_bytes=d["local_rules"],
                ).status
                == "VALIDATED"
            )

    cit1_id = _create_user_and_login(client, sf, email="cit1-p5@example.invalid", role=UserRole.CITIZEN)

    # Submit C001 under V1, then activate V2 -> V3 so grievance is reconciled to V3 (missing landmark & access_blocked)
    r_sub = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p5-sub-1"},
        json={
            "category_id": "C001",
            "title": "Pothole in Nanded under V1",
            "complaint_text": "Large pothole near gate requiring follow-up after V3.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Main Gate",
            "confirm_submission": True,
        },
    )
    assert r_sub.status_code == 201
    gid = r_sub.json()["grievance_id"]

    with sf() as db:
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)

    # Citizen GET detail exposes remaining missing_required_fields from V3
    detail = client.get(f"/api/v1/grievances/{gid}")
    assert detail.status_code == 200
    ps = detail.json()["policy_state"]
    assert ps["effective_policy_version_code"] == "V3"
    assert [f["field_id"] for f in ps["missing_required_fields"]] == ["landmark", "access_blocked"]

    # Partial follow-up (only landmark) -> completed=False, access_blocked remains
    r_part = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": "p5-fu-1"},
        json={"answers_json": {"landmark": "SECRET_LANDMARK_NEVER_AUDIT"}},
    )
    assert r_part.status_code == 200, r_part.text
    b_part = r_part.json()
    assert b_part["completed"] is False
    assert [f["field_id"] for f in b_part["missing_required_fields"]] == ["access_blocked"]
    assert b_part["answers_json"] == {"landmark": "SECRET_LANDMARK_NEVER_AUDIT"}

    # Replay same Idempotency-Key + same payload -> idempotent_replay=True
    r_rep = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": "p5-fu-1"},
        json={"answers_json": {"landmark": "SECRET_LANDMARK_NEVER_AUDIT"}},
    )
    assert r_rep.status_code == 200
    assert r_rep.json()["idempotent_replay"] is True
    assert r_rep.headers.get("X-Idempotent-Replay") == "true"

    # Same Idempotency-Key + different payload -> 409 Conflict
    r_conf = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": "p5-fu-1"},
        json={"answers_json": {"landmark": "Different Landmark"}},
    )
    assert r_conf.status_code == 409

    # Activate V4 globally, but DO NOT reconcile this grievance if testing stored-version consistency:
    # Actually V4 activation reconciles open grievances to V4; to prove stored-version consistency,
    # pin a second open grievance at V2/V3 or test invalid V4-only field against V3 before V4!
    # Here we test V3 validation: 'days_seen' (V4-only) is UNKNOWN_FIELD under V3!
    r_v4_field_on_v3 = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": "p5-fu-bad-v4"},
        json={"answers_json": {"days_seen": 5}},
    )
    assert r_v4_field_on_v3.status_code == 422

    # Concurrent complete follow-up submission (access_blocked=True) -> merges with landmark
    def _send_complete():
        return client.post(
            f"/api/v1/grievances/{gid}/follow-up",
            headers={"Idempotency-Key": "p5-fu-2"},
            json={"answers_json": {"access_blocked": True}},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_send_complete)
        f2 = pool.submit(_send_complete)
        res1, res2 = f1.result(), f2.result()

    assert res1.status_code == 200 and res2.status_code == 200
    assert sorted([res1.json()["idempotent_replay"], res2.json()["idempotent_replay"]]) == [False, True]
    assert res1.json()["completed"] is True
    assert res1.json()["answers_json"] == {
        "landmark": "SECRET_LANDMARK_NEVER_AUDIT",
        "access_blocked": True,
    }

    # Verify audit log does NOT leak raw answer values
    with sf() as db:
        audits = db.scalars(
            select(AuditLog).where(AuditLog.action == AuditAction.CITIZEN_FOLLOWUP_SUBMITTED.value)
        ).all()
        assert len(audits) == 2
        for a in audits:
            assert "SECRET_LANDMARK_NEVER_AUDIT" not in a.summary
            assert "SECRET_LANDMARK_NEVER_AUDIT" not in str(a.metadata_json)

    # Other citizen gets 404; officer gets 403
    client.cookies.clear()
    _create_user_and_login(client, sf, email="cit2-p5@example.invalid", role=UserRole.CITIZEN)
    assert (
        client.post(
            f"/api/v1/grievances/{gid}/follow-up",
            headers={"Idempotency-Key": "p5-unauth"},
            json={"answers_json": {"access_blocked": False}},
        ).status_code
        == 404
    )

    client.cookies.clear()
    _create_user_and_login(client, sf, email="off-p5@example.invalid", role=UserRole.OFFICER)
    assert (
        client.post(
            f"/api/v1/grievances/{gid}/follow-up",
            headers={"Idempotency-Key": "p5-off"},
            json={"answers_json": {"access_blocked": False}},
        ).status_code
        == 403
    )

    # Closed grievance rejects follow-up with 409
    with sf() as db:
        g_row = db.get(Grievance, gid)
        assert g_row is not None
        g_row.status = "CLOSED"
        g_row.closed_at = datetime.now(timezone.utc)
        db.commit()

    client.cookies.clear()
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "cit1-p5@example.invalid", "password": "StrongTestPassword!123"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/grievances/{gid}/follow-up",
            headers={"Idempotency-Key": "p5-closed"},
            json={"answers_json": {"landmark": "Updated"}},
        ).status_code
        == 409
    )
    assert cit1_id


def test_followup_long_idempotency_key_and_terminal_statuses(phase5_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase5_env
    with sf() as db:
        admin = User(
            email="admin-p5b@example.invalid",
            full_name="Admin P5B",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        db.add(admin)
        db.commit()
        admin_id = admin.user_id
        d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V2")
        assert (
            import_policy_snapshot(
                db,
                version_code="V2",
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
            ).status
            == "VALIDATED"
        )

    _create_user_and_login(client, sf, email="cit-p5b@example.invalid", role=UserRole.CITIZEN)
    r_sub = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p5b-sub-1"},
        json={
            "category_id": "C001",
            "title": "Pothole long key test",
            "complaint_text": "Pothole submitted before V2 activation for long key test.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Station",
            "confirm_submission": True,
        },
    )
    assert r_sub.status_code == 201
    gid = r_sub.json()["grievance_id"]

    with sf() as db:
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)

    # 128-character Idempotency-Key must not overflow activation_request_id String(128)
    long_key = "k" * 128
    r_ok = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": long_key},
        json={"answers_json": {"landmark": "Railway Station"}},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["completed"] is True

    r_rep = client.post(
        f"/api/v1/grievances/{gid}/follow-up",
        headers={"Idempotency-Key": long_key},
        json={"answers_json": {"landmark": "Railway Station"}},
    )
    assert r_rep.status_code == 200
    assert r_rep.json()["idempotent_replay"] is True

    # Verify RESOLVED and REJECTED both reject follow-up with 409
    for terminal in ("RESOLVED", "REJECTED"):
        with sf() as db:
            g = db.get(Grievance, gid)
            assert g is not None
            g.status = terminal
            db.commit()
        r_term = client.post(
            f"/api/v1/grievances/{gid}/follow-up",
            headers={"Idempotency-Key": f"p5b-{terminal.lower()}"},
            json={"answers_json": {"landmark": "New"}},
        )
        assert r_term.status_code == 409
