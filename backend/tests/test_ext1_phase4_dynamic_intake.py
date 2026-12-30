"""Phase 4 tests for dynamic grievance intake, active policy enforcement, and SLA state."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.ai.sla_engine import SlaRiskLevel, calculate_grievance_sla_status
from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    Grievance,
    GrievancePolicyState,
    PolicyVersion,
    PolicyVersionStatus,
    User,
    UserRole,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-ext1-phase4-dynamic-intake-32b!"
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
def phase4_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase4_intake.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)

    # Seed V1 datasets before 0020 so V1 snapshot is populated faithfully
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


def test_dynamic_intake_across_v1_v2_v3_v4_and_sla_state(phase4_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase4_env
    with sf() as db:
        admin = User(
            email="admin-p4@example.invalid",
            full_name="Admin P4",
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
            imp = import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
            )
            assert imp.status == "VALIDATED"

    _create_user_and_login(client, sf, email="cit-p4@example.invalid", role=UserRole.CITIZEN)

    # 1. Under V1: C001 Nanded succeeds with no dynamic fields -> D001, 5 days
    r_v1 = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v1-1"},
        json={
            "category_id": "C001",
            "title": "Pothole near market V1",
            "complaint_text": "Large pothole causing traffic delay in Nanded.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Market",
            "confirm_submission": True,
        },
    )
    assert r_v1.status_code == 201, r_v1.text
    g1_id = r_v1.json()["grievance_id"]
    with sf() as db:
        s1 = db.get(GrievancePolicyState, g1_id)
        assert s1 is not None
        assert s1.effective_policy_version_code == "V1"
        assert s1.effective_department_id == "D001"
        assert s1.effective_sla_days == 5

    # 2. Activate V2 without restart -> schema updates immediately
    with sf() as db:
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)

    schema_v2 = client.get("/api/v1/intake/active-schema")
    assert schema_v2.status_code == 200
    assert schema_v2.json()["version_code"] == "V2"
    assert len(schema_v2.json()["fields"]) == 4

    # Missing required 'landmark' under V2 -> 422 structured error
    r_v2_missing = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v2-miss"},
        json={
            "category_id": "C001",
            "title": "Pothole near school V2",
            "complaint_text": "Deep pothole near school gate in Nanded.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "School Gate",
            "confirm_submission": True,
        },
    )
    assert r_v2_missing.status_code == 422
    assert r_v2_missing.json()["detail"]["missing_fields"][0]["field_id"] == "landmark"

    # Unknown field rejected
    r_v2_unknown = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v2-unk"},
        json={
            "category_id": "C001",
            "title": "Pothole near school V2",
            "complaint_text": "Deep pothole near school gate in Nanded.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "School Gate",
            "confirm_submission": True,
            "answers_json": {"landmark": "School Gate", "floor_number": 2},
        },
    )
    assert r_v2_unknown.status_code == 422
    assert any(e["error_code"] == "UNKNOWN_FIELD" for e in r_v2_unknown.json()["detail"]["field_errors"])

    # V2 allows affected_sites up to 500; local rule Bhokar -> D001 / 3 days
    r_v2_ok = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v2-ok"},
        json={
            "category_id": "C001",
            "title": "Pothole in Bhokar V2",
            "complaint_text": "Major pothole near Bhokar bus stand.",
            "input_language": "en",
            "broad_location_taluka": "Bhokar",
            "broad_location_locality": "Bus Stand",
            "confirm_submission": True,
            "answers_json": {"landmark": "Bus Stand", "affected_sites": 500, "recurring": True},
        },
    )
    assert r_v2_ok.status_code == 201, r_v2_ok.text
    g2_id = r_v2_ok.json()["grievance_id"]
    with sf() as db:
        s2 = db.get(GrievancePolicyState, g2_id)
        assert s2 is not None
        assert s2.effective_policy_version_code == "V2"
        assert s2.effective_department_id == "D001"
        assert s2.effective_sla_days == 3

    # 3. Activate V3 -> impact='district' allowed, access_blocked boolean validated
    with sf() as db:
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)

    r_v3_bad_bool = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v3-badbool"},
        json={
            "category_id": "C001",
            "title": "Pothole V3 bad bool",
            "complaint_text": "Pothole blocking road access in Nanded.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Main Road",
            "confirm_submission": True,
            "answers_json": {"landmark": "Main Road", "access_blocked": "yes"},
        },
    )
    assert r_v3_bad_bool.status_code == 422
    assert any(e["error_code"] == "INVALID_BOOLEAN" for e in r_v3_bad_bool.json()["detail"]["field_errors"])

    r_v3_ok = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v3-ok"},
        json={
            "category_id": "C001",
            "title": "Pothole V3 valid",
            "complaint_text": "Pothole blocking district road access.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Main Road",
            "confirm_submission": True,
            "answers_json": {
                "landmark": "Main Road",
                "access_blocked": True,
                "impact": "district",
                "time_band": "morning",
            },
        },
    )
    assert r_v3_ok.status_code == 201, r_v3_ok.text

    # 4. Activate V4 -> affected_sites narrows to 1..100, days_seen & channel validated
    with sf() as db:
        activate_policy_version(db, version_code="V4", admin_user_id=admin_id)

    r_v4_range = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v4-range"},
        json={
            "category_id": "C001",
            "title": "Pothole V4 out of range",
            "complaint_text": "Pothole reported for V4 range boundary test.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Civil Lines",
            "confirm_submission": True,
            "answers_json": {
                "landmark": "Civil Hospital",
                "access_blocked": False,
                "days_seen": 10,
                "affected_sites": 150,
            },
        },
    )
    assert r_v4_range.status_code == 422
    assert any(
        e["error_code"] == "INTEGER_OUT_OF_RANGE"
        for e in r_v4_range.json()["detail"]["field_errors"]
    )

    r_v4_ok = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-v4-ok"},
        json={
            "category_id": "C001",
            "title": "Pothole V4 valid",
            "complaint_text": "Pothole reported with valid V4 fields.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Civil Lines",
            "confirm_submission": True,
            "answers_json": {
                "landmark": "Civil Hospital",
                "access_blocked": False,
                "days_seen": 10,
                "affected_sites": 100,
                "channel": "portal",
            },
        },
    )
    assert r_v4_ok.status_code == 201, r_v4_ok.text
    g4_id = r_v4_ok.json()["grievance_id"]
    with sf() as db:
        g4 = db.get(Grievance, g4_id)
        s4 = db.get(GrievancePolicyState, g4_id)
        assert g4 is not None and s4 is not None
        assert s4.effective_policy_version_code == "V4"
        assert s4.effective_escalation_hours == "12|6"
        assert s4.effective_evidence_mode == "before_after"
        assert s4.answers_json["affected_sites"] == 100

        # Verify calculate_grievance_sla_status uses effective_sla_due_at
        sla = calculate_grievance_sla_status(
            db,
            g4,
            now_utc=g4.created_at.replace(tzinfo=timezone.utc) + timedelta(days=s4.effective_sla_days + 1),
        )
        assert sla.risk_level == SlaRiskLevel.BREACHED


def test_missing_active_policy_fails_closed_503(phase4_env):
    client, sf = phase4_env
    _create_user_and_login(client, sf, email="cit-noactive@example.invalid", role=UserRole.CITIZEN)

    with sf() as db:
        v1 = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V1"))
        assert v1 is not None
        v1.status = PolicyVersionStatus.SUPERSEDED.value
        db.commit()

    res = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p4-no-active"},
        json={
            "category_id": "C001",
            "title": "No active policy test",
            "complaint_text": "Submission must fail closed when no active policy exists.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Market",
            "confirm_submission": True,
        },
    )
    assert res.status_code == 503
