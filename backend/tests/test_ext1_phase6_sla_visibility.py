"""Phase 6 tests for SLA reconciliation and citizen-facing SLA visibility."""

from collections.abc import Generator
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
    GrievanceStatus,
    User,
    UserRole,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-ext1-phase6-sla-secret-32b!!!"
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
def phase6_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase6_sla.db"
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


def test_sla_reconciliation_preserves_timestamps_and_exposes_citizen_sla(phase6_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase6_env
    with sf() as db:
        admin = User(
            email="admin-p6@test.local",
            full_name="Admin P6",
            password_hash=hash_password("StrongAdminPassword!123"),
            role=UserRole.ADMIN.value,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(admin)
        db.commit()
        admin_id = admin.user_id

    citizen_id = _create_user_and_login(
        client, sf, email="citizen-p6@test.local", role=UserRole.CITIZEN
    )

    # Submit a grievance under V1
    sub = client.post(
        "/api/v1/grievances",
        headers={"Idempotency-Key": "p6-submit-001"},
        json={
            "category_id": "C001",
            "title": "Main road deep pothole near bus stand",
            "complaint_text": "Large dangerous pothole causing traffic disruption near the bus stand.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Shivajinagar",
            "confirm_submission": True,
        },
    )
    assert sub.status_code == 201, sub.text
    created_data = sub.json()
    gid = created_data["grievance_id"]
    assert created_data["sla"] is not None
    assert created_data["sla"]["based_on_policy_snapshot"] is True
    assert created_data["sla"]["policy_version_code"] == "V1"

    # Capture original submission timestamp and original immutable SLA due date
    with sf() as db:
        g_orig = db.get(Grievance, gid)
        assert g_orig is not None
        orig_created_at = g_orig.created_at
        orig_sla_due_at = g_orig.sla_due_at
        orig_policy_sla_days = g_orig.policy_sla_days
        # Mark IN_PROGRESS to verify reconciliation preserves officer-progressed status
        g_orig.status = GrievanceStatus.IN_PROGRESS.value
        db.commit()

    # Import & activate V2
    with sf() as db:
        v2_files = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V2")
        import_policy_snapshot(
            db,
            version_code="V2",
            department_directory_bytes=v2_files["department_directory"],
            fields_bytes=v2_files["fields"],
            category_master_bytes=v2_files["grievance_category_master"],
            local_rules_bytes=v2_files["local_rules"],
            import_request_id="p6-imp-v2",
        )
        act1 = activate_policy_version(
            db,
            version_code="V2",
            admin_user_id=admin_id,
            activation_request_id="p6-act-v2-1",
        )
        assert act1.idempotent_replay is False
        # Replay activation: must not create duplicate reconciliation or audit events
        act2 = activate_policy_version(
            db,
            version_code="V2",
            admin_user_id=admin_id,
            activation_request_id="p6-act-v2-2",
        )
        assert act2.idempotent_replay is True

        g_after = db.get(Grievance, gid)
        state = db.get(GrievancePolicyState, gid)
        recs = list(
            db.scalars(
                select(GrievancePolicyReconciliation).where(
                    GrievancePolicyReconciliation.grievance_id == gid
                )
            ).all()
        )
        audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.POLICY_VERSION_ACTIVATED.value
                )
            ).all()
        )

    assert g_after is not None and state is not None
    # Original submission timestamp, status, and immutable submission SLA snapshot preserved
    assert g_after.created_at == orig_created_at
    assert g_after.sla_due_at == orig_sla_due_at
    assert g_after.policy_sla_days == orig_policy_sla_days
    assert g_after.status == GrievanceStatus.IN_PROGRESS.value
    # Reconciled SLA calculated from original created_at + effective_sla_days
    expected_due = orig_created_at + timedelta(days=state.effective_sla_days)
    assert abs((state.effective_sla_due_at - expected_due).total_seconds()) < 1.0
    assert state.effective_policy_version_code == "V2"
    # No duplicate reconciliation or activation audit rows
    assert len(recs) == 1
    assert len(audits) == 1

    # Citizen GET detail and list endpoints expose citizen-safe SLA summary
    detail = client.get(f"/api/v1/grievances/{gid}")
    assert detail.status_code == 200, detail.text
    djson = detail.json()
    sla = djson["sla"]
    assert sla is not None
    assert sla["based_on_policy_snapshot"] is True
    assert sla["policy_version_code"] == "V2"
    assert sla["sla_days"] == state.effective_sla_days
    assert sla["risk_level"] in {"NORMAL", "AT_RISK", "HIGH_BREACH_RISK", "BREACHED"}
    assert isinstance(sla["is_overdue"], bool)
    assert isinstance(sla["elapsed_hours"], float)
    assert isinstance(sla["remaining_hours"], float)
    assert isinstance(sla["utilization_ratio"], float)
    # Ensure internal policy administration fields are not leaked
    assert "effective_escalation_hours" not in djson
    assert "effective_evidence_mode" not in djson
    assert "effective_policy_version_id" not in djson["policy_state"]

    listed = client.get("/api/v1/grievances")
    assert listed.status_code == 200, listed.text
    matched = [x for x in listed.json()["items"] if x["grievance_id"] == gid]
    assert len(matched) == 1
    assert matched[0]["sla"]["policy_version_code"] == "V2"

    # Legacy grievance fallback: create a row with no GrievancePolicyState record
    legacy_created = datetime.now(timezone.utc) - timedelta(days=10)
    with sf() as db:
        legacy = Grievance(
            citizen_user_id=citizen_id,
            idempotency_key="p6-legacy-001",
            idempotency_request_hash="a" * 64,
            category_id="C001",
            department_id=g_after.department_id,
            policy_category="Roads",
            policy_subcategory="Pothole",
            policy_department_id=g_after.department_id,
            policy_department_name="Public Works",
            policy_sla_days=3,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="MEDIUM",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Legacy test fixture",
            citizen_confirmed=True,
            title="Legacy road complaint without policy state",
            complaint_text="Historical grievance submitted before policy state table existed.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Old Town",
            status=GrievanceStatus.IN_PROGRESS.value,
            priority="MEDIUM",
            sla_due_at=legacy_created + timedelta(days=3),
            created_at=legacy_created,
            updated_at=legacy_created,
        )
        db.add(legacy)
        db.commit()
        legacy_id = legacy.grievance_id

    leg_res = client.get(f"/api/v1/grievances/{legacy_id}")
    assert leg_res.status_code == 200, leg_res.text
    leg_sla = leg_res.json()["sla"]
    assert leg_sla is not None
    assert leg_sla["based_on_policy_snapshot"] is False
    assert leg_sla["policy_version_code"] is None
    assert leg_sla["sla_days"] == 3
    assert leg_sla["is_overdue"] is True
    assert leg_sla["risk_level"] == "BREACHED"
