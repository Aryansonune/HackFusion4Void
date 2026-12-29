"""Phase 3 tests for Extension 1 runtime policy activation, locking, resolver, and reconciliation."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.main import app
from app.models import (
    AuditAction,
    AuditLog,
    DepartmentDirectory,
    Grievance,
    GrievanceCategoryMaster,
    GrievancePolicyReconciliation,
    GrievancePolicyState,
    PolicyVersion,
    PolicyVersionStatus,
    User,
    UserRole,
)
from app.services.active_policy_resolver import (
    ActivePolicyNotFoundError,
    get_active_policy_version,
    resolve_effective_policy_for_category,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-ext1-phase3-activation-secret-32b!"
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
def phase3_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase3_activation.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)

    command.upgrade(cfg, "0019_phase418_refresh_tokens")
    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        db.add(
            DepartmentDirectory(
                department_id="D001",
                department_name="Public Works Department",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="Nanded",
                contact_email_demo="pwd@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="MOCK-WEBHOOK-D001",
                is_real_contact=False,
                notes="Synthetic",
            )
        )
        db.flush()
        db.add(
            GrievanceCategoryMaster(
                category_id="C001",
                category="Roads and Infrastructure",
                subcategory="Potholes / damaged roads",
                responsible_department_id="D001",
                responsible_department="Public Works Department",
                default_assignee="PWD Duty Officer",
                sla_days=5,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="Standard",
            )
        )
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


def test_ordered_activation_resolver_and_open_grievance_reconciliation(phase3_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase3_env
    _create_user_and_login(client, sf, email="admin-p3@example.invalid", role=UserRole.ADMIN)

    # Create 1 OPEN overdue C001 Nanded grievance and 1 CLOSED C001 Nanded grievance under V1
    orig_submitted = datetime.now(timezone.utc) - timedelta(days=10)
    with sf() as db:
        cit = User(
            email="cit-p3@example.invalid",
            full_name="Citizen P3",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add(cit)
        db.flush()
        open_g = Grievance(
            grievance_id="g-open-c001",
            citizen_user_id=cit.user_id,
            category_id="C001",
            department_id="D001",
            policy_category="Roads and Infrastructure",
            policy_subcategory="Potholes / damaged roads",
            policy_department_id="D001",
            policy_department_name="Public Works Department",
            policy_sla_days=5,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="HIGH",
            policy_auto_resolution_allowed=True,
            policy_requires_human_review=False,
            policy_auto_close_allowed=True,
            policy_routing_mode="STANDARD_ELIGIBLE",
            policy_note="Standard",
            title="Pothole near Nanded station",
            complaint_text="Large pothole on main road.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Station Road",
            status="SUBMITTED",
            priority="HIGH",
            created_at=orig_submitted,
            sla_due_at=orig_submitted + timedelta(days=5),
            idempotency_key="p3-open-1",
            idempotency_request_hash="a" * 64,
        )
        closed_g = Grievance(
            grievance_id="g-closed-c001",
            citizen_user_id=cit.user_id,
            category_id="C001",
            department_id="D001",
            policy_category="Roads and Infrastructure",
            policy_subcategory="Potholes / damaged roads",
            policy_department_id="D001",
            policy_department_name="Public Works Department",
            policy_sla_days=5,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="HIGH",
            policy_auto_resolution_allowed=True,
            policy_requires_human_review=False,
            policy_auto_close_allowed=True,
            policy_routing_mode="STANDARD_ELIGIBLE",
            policy_note="Standard",
            title="Old repaired pothole",
            complaint_text="Already closed.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Vazirabad",
            status="CLOSED",
            priority="HIGH",
            created_at=orig_submitted,
            sla_due_at=orig_submitted + timedelta(days=5),
            idempotency_key="p3-closed-1",
            idempotency_request_hash="b" * 64,
        )
        db.add_all([open_g, closed_g])
        db.commit()

        # Import V2, V3, V4 as VALIDATED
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

    # Out-of-order V3 activation while V1 is ACTIVE must fail with 409
    bad_order = client.post("/api/v1/admin/policies/V3/activate", json={})
    assert bad_order.status_code == 409

    # Non-existent version -> 404
    missing_ver = client.post("/api/v1/admin/policies/V99/activate", json={})
    assert missing_ver.status_code == 404

    # Activate V2
    act_v2 = client.post(
        "/api/v1/admin/policies/V2/activate",
        json={"activation_request_id": "act-v2-1"},
    )
    assert act_v2.status_code == 200, act_v2.text
    b2 = act_v2.json()
    assert b2["version_code"] == "V2"
    assert b2["previous_active_version_code"] == "V1"
    assert b2["status"] == "ACTIVE"
    assert b2["reconciled_open_grievances"] == 1
    assert b2["grievances_missing_fields"] == 1
    assert b2["idempotent_replay"] is False

    # Repeated activation of V2 -> idempotent replay, zero duplicate reconciliations
    rep_v2 = client.post("/api/v1/admin/policies/V2/activate", json={})
    assert rep_v2.status_code == 200
    assert rep_v2.json()["idempotent_replay"] is True

    # Reactivating SUPERSEDED V1 -> 409
    react_v1 = client.post("/api/v1/admin/policies/V1/activate", json={})
    assert react_v1.status_code == 409

    # Runtime resolver immediately sees V2 without restart
    with sf() as db:
        active = get_active_policy_version(db)
        assert active.version_code == "V2"
        eff_nanded = resolve_effective_policy_for_category(db, category_id="C001", taluka="Nanded")
        assert eff_nanded.department_id == "D021"
        assert eff_nanded.sla_days == 4
        assert eff_nanded.required_fields == ["landmark"]

        eff_bhokar = resolve_effective_policy_for_category(db, category_id="C001", taluka="Bhokar")
        assert eff_bhokar.department_id == "D001"
        assert eff_bhokar.sla_days == 3
        assert eff_bhokar.local_rule_applied is True

        # Verify open grievance reconciliation preserved created_at and calculated due date from created_at
        g_open = db.get(Grievance, "g-open-c001")
        assert g_open is not None
        assert g_open.department_id == "D021"
        assert g_open.policy_sla_days == 5  # immutable original snapshot preserved
        state = db.get(GrievancePolicyState, "g-open-c001")
        assert state is not None
        assert state.effective_policy_version_code == "V2"
        assert state.effective_sla_days == 4
        assert state.effective_sla_due_at.replace(tzinfo=timezone.utc) == (
            orig_submitted + timedelta(days=4)
        )
        assert state.missing_required_fields_json == ["landmark"]

        # Closed grievance untouched
        assert db.get(GrievancePolicyState, "g-closed-c001") is None
        recs = db.scalars(select(GrievancePolicyReconciliation)).all()
        assert len(recs) == 1
        assert recs[0].grievance_id == "g-open-c001"

        # Audit log recorded
        audits = db.scalars(
            select(AuditLog).where(AuditLog.action == AuditAction.POLICY_VERSION_ACTIVATED.value)
        ).all()
        assert len(audits) == 1

    # Continue ordered activation V2 -> V3 -> V4
    assert client.post("/api/v1/admin/policies/V3/activate", json={}).status_code == 200
    assert client.post("/api/v1/admin/policies/V4/activate", json={}).status_code == 200
    with sf() as db:
        assert get_active_policy_version(db).version_code == "V4"
        eff_v4 = resolve_effective_policy_for_category(db, category_id="C001", taluka="Nanded")
        assert eff_v4.escalation_hours == "12|6"
        assert eff_v4.evidence_mode == "before_after"


def test_concurrent_activation_same_policy_and_missing_active_guard(phase3_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase3_env
    admin_id = _create_user_and_login(client, sf, email="admin-conc3@example.invalid", role=UserRole.ADMIN)

    with sf() as db:
        d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V2")
        imp = import_policy_snapshot(
            db,
            version_code="V2",
            department_directory_bytes=d["department_directory"],
            fields_bytes=d["fields"],
            category_master_bytes=d["grievance_category_master"],
            local_rules_bytes=d["local_rules"],
        )
        assert imp.status == "VALIDATED"

    def _activate_v2():
        with sf() as db:
            return activate_policy_version(db, version_code="V2", admin_user_id=admin_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_activate_v2)
        f2 = pool.submit(_activate_v2)
        r1, r2 = f1.result(), f2.result()

    assert r1.version_code == "V2" and r2.version_code == "V2"
    assert sorted([r1.idempotent_replay, r2.idempotent_replay]) == [False, True]

    with sf() as db:
        active_count = db.scalar(
            select(func.count())
            .select_from(PolicyVersion)
            .where(PolicyVersion.status == PolicyVersionStatus.ACTIVE.value)
        )
        assert active_count == 1


def test_active_policy_missing_raises_cleanly(tmp_path: Path):
    db_file = tmp_path / "no_active.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")
    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        v1 = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V1"))
        assert v1 is not None
        v1.status = PolicyVersionStatus.SUPERSEDED.value
        db.commit()
        with pytest.raises(ActivePolicyNotFoundError):
            get_active_policy_version(db)
    engine.dispose()


def test_postgresql_concurrent_activation_locking():
    db_url = settings.database_url
    if not db_url or not db_url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL is not configured.")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    try:
        # Concurrent idempotent activation of V1 across 2 real PostgreSQL sessions
        # exercises SELECT ... FOR UPDATE on GLOBAL ACTIVE without mutating V1.
        def _activate_v1():
            with sf() as db:
                return activate_policy_version(
                    db,
                    version_code="V1",
                    admin_user_id="00000000-0000-0000-0000-000000000001",
                    activation_request_id="pg-conc-v1",
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_activate_v1)
            f2 = pool.submit(_activate_v1)
            r1, r2 = f1.result(), f2.result()

        assert r1.version_code == "V1" and r2.version_code == "V1"
        assert r1.idempotent_replay is True and r2.idempotent_replay is True
        assert get_active_policy_version(sf()).version_code == "V1"
    finally:
        engine.dispose()
