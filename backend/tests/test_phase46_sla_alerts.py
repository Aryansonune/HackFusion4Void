"""Phase 4.6 Stage 2 tests: SLA alerts API, persistent mock escalation, RBAC, concurrency, and audit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select, text

from app.ai.sla_engine import SlaRiskLevel
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditLog,
    AuditRetentionClass,
    DepartmentDirectory,
    Grievance,
    GrievanceStatus,
    SlaEscalation,
    User,
    UserRole,
)
from app.services.action_webhook_service import dispatch_mock_sla_escalation, list_sla_alerts

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase46SlaAlertsJwtSecretKey_WithStrongEntropy_123456"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def sla_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase46_sla.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "auto_assignment_on_submit", False)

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
        yield client, session_factory, db_url

    app.dependency_overrides.clear()
    engine.dispose()


def _seed_users(session_factory) -> tuple[dict[str, str], dict[str, User]]:
    pw_hash = hash_password("StrongSlaPass!123")
    with session_factory() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.sla@nanded.demo.invalid",
            full_name="SLA Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        officer_d002 = User(
            user_id=str(uuid.uuid4()),
            email="officer.water.sla@nanded.demo.invalid",
            full_name="Water Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d005_std = User(
            user_id=str(uuid.uuid4()),
            email="officer.elec.std.sla@nanded.demo.invalid",
            full_name="Elec Standard",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d005_sens = User(
            user_id=str(uuid.uuid4()),
            email="officer.elec.sens.sla@nanded.demo.invalid",
            full_name="Elec Sensitive",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="citizen.sla@nanded.demo.invalid",
            full_name="Citizen SLA",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, officer_d002, officer_d005_std, officer_d005_sens, citizen])
        db.commit()

        toks = {
            "admin": create_access_token(
                user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d002": create_access_token(
                user_id=officer_d002.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d005_std": create_access_token(
                user_id=officer_d005_std.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d005_sens": create_access_token(
                user_id=officer_d005_sens.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "citizen": create_access_token(
                user_id=citizen.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
        }
        users = {
            "admin": admin,
            "officer_d002": officer_d002,
            "officer_d005_std": officer_d005_std,
            "officer_d005_sens": officer_d005_sens,
            "citizen": citizen,
        }
        return toks, users


def _submit_grievance(
    client: TestClient,
    token: str,
    *,
    category_id: str,
    title: str,
    complaint_text: str,
) -> dict:
    resp = client.post(
        "/api/v1/grievances",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": f"sla-key-{uuid.uuid4()}",
        },
        json={
            "category_id": category_id,
            "title": title,
            "complaint_text": complaint_text,
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Waghala Ward 4",
            "confirm_submission": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_sla_alerts_rbac_active_only_sorting_and_invalid_record(
    sla_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sf, _db_url = sla_env
    toks, users = _seed_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    elec_std_hdr = {"Authorization": f"Bearer {toks['officer_d005_std']}"}
    cit_hdr = {"Authorization": f"Bearer {toks['citizen']}"}

    g_water = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water outage Waghala",
        complaint_text="Main drinking water line pressure dropped 9876543210 citizen@example.com.",
    )
    g_water_2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Water valve repair needed",
        complaint_text="Valve leakage causing irregular drinking water supply in ward.",
    )
    g_water_3 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Overhead tank water delay",
        complaint_text="Morning water supply delayed by several hours in Waghala.",
    )
    g_water_closed = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Resolved water complaint",
        complaint_text="Already resolved complaint that must not appear in alerts.",
    )
    g_sens = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Exposed live electric wire",
        complaint_text="Dangerous exposed live wire near primary school gate.",
    )

    # Mark one grievance CLOSED via direct test setup so active-only filter is verified.
    with sf() as db:
        row_closed = db.get(Grievance, g_water_closed["grievance_id"])
        assert row_closed is not None
        row_closed.status = GrievanceStatus.CLOSED.value
        db.commit()

    # Citizen blocked (403)
    assert client.get("/api/v1/sla/alerts", headers=cit_hdr).status_code == 403
    # Cross-department query denied (403)
    assert client.get("/api/v1/sla/alerts?department_id=D005", headers=water_hdr).status_code == 403

    # Un-cleared D005 officer must not see sensitive C010 grievance
    r_elec_std = client.get("/api/v1/sla/alerts", headers=elec_std_hdr)
    assert r_elec_std.status_code == 200
    assert all(item["grievance_id"] != g_sens["grievance_id"] for item in r_elec_std.json()["items"])

    # Verify HTTP endpoint for admin sees active grievances only and excludes citizen_user_id/complaint_text
    r_admin = client.get("/api/v1/sla/alerts", headers=admin_hdr)
    assert r_admin.status_code == 200
    admin_ids = {item["grievance_id"] for item in r_admin.json()["items"]}
    assert g_water_closed["grievance_id"] not in admin_ids
    assert g_sens["grievance_id"] in admin_ids
    for item in r_admin.json()["items"]:
        assert "citizen_user_id" not in item
        assert "complaint_text" not in item

    # Verify deterministic severity sorting & invalid SLA record handling WITHOUT altering DB triggers
    from app.ai.sla_engine import calculate_sla_status as _real_calc_sla
    from app.services import action_webhook_service as _aw_svc

    base = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    due_by_gid: dict[str, tuple[datetime, datetime]] = {
        g_water["grievance_id"]: (base, base + timedelta(hours=100)),  # BREACHED at +105h
        g_water_2["grievance_id"]: (base + timedelta(hours=10), base + timedelta(hours=110)),  # HIGH_BREACH_RISK
        g_water_3["grievance_id"]: (base + timedelta(hours=30), base + timedelta(hours=130)),  # AT_RISK
        g_sens["grievance_id"]: (base + timedelta(hours=65), base + timedelta(hours=165)),  # NORMAL
    }
    with sf() as db:
        rows_by_key = {
            (db.get(Grievance, gid).created_at, db.get(Grievance, gid).sla_due_at): gid
            for gid in due_by_gid
        }
        invalid_gid: str | None = None

        def _fake_calc(*, created_at, sla_due_at=None, policy_sla_days=None, now_utc=None):
            gid = rows_by_key.get((created_at, sla_due_at))
            if gid == invalid_gid:
                raise ValueError("Simulated invalid SLA snapshot")
            if gid in due_by_gid:
                c_at, d_at = due_by_gid[gid]
                return _real_calc_sla(created_at=c_at, sla_due_at=d_at, now_utc=base + timedelta(hours=105))
            return _real_calc_sla(
                created_at=created_at,
                sla_due_at=sla_due_at,
                policy_sla_days=policy_sla_days,
                now_utc=now_utc,
            )

        monkeypatch.setattr(_aw_svc, "calculate_sla_status", _fake_calc)
        res = list_sla_alerts(db, user=users["admin"], now_utc=base + timedelta(hours=105))
        ordered = [(i.grievance_id, i.risk_level) for i in res.items]
        assert ordered == [
            (g_water["grievance_id"], SlaRiskLevel.BREACHED),
            (g_water_2["grievance_id"], SlaRiskLevel.HIGH_BREACH_RISK),
            (g_water_3["grievance_id"], SlaRiskLevel.AT_RISK),
            (g_sens["grievance_id"], SlaRiskLevel.NORMAL),
        ]

        # Verify invalid SLA record is skipped cleanly without crashing
        invalid_gid = g_water_3["grievance_id"]
        res_skip = list_sla_alerts(db, user=users["admin"], now_utc=base + timedelta(hours=105))
        assert res_skip.skipped_invalid_records == 1
        assert len(res_skip.items) == 3

        # Confirm grievance status was never mutated by alert reads
        assert db.get(Grievance, g_water["grievance_id"]).status == GrievanceStatus.SUBMITTED.value


def test_mock_escalation_idempotency_concurrency_rbac_retention_and_no_http(
    sla_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sf, db_url = sla_env
    toks, users = _seed_users(sf)
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    elec_std_hdr = {"Authorization": f"Bearer {toks['officer_d005_std']}"}
    elec_sens_hdr = {"Authorization": f"Bearer {toks['officer_d005_sens']}"}
    cit_hdr = {"Authorization": f"Bearer {toks['citizen']}"}

    # Guarantee zero real outbound HTTP requests are ever attempted
    def _forbid_http(*_args, **_kwargs):
        raise AssertionError("Real outbound HTTP request attempted during mock escalation!")

    monkeypatch.setattr(httpx.Client, "send", _forbid_http)

    g_water = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water outage escalation test",
        complaint_text="Irregular drinking water supply 9876543210 citizen@example.com.",
    )
    g_sens = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Exposed wire escalation test",
        complaint_text="Live wire hanging near school playground.",
    )
    g_closed = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Closed grievance ineligible",
        complaint_text="Must reject escalation with 409.",
    )
    with sf() as db:
        row_c = db.get(Grievance, g_closed["grievance_id"])
        assert row_c is not None
        row_c.status = GrievanceStatus.RESOLVED.value
        db.commit()
        d002_webhook = db.get(DepartmentDirectory, "D002").mock_webhook_id

    # Authorization checks
    assert client.post(f"/api/v1/grievances/{g_water['grievance_id']}/escalate", headers=cit_hdr).status_code == 403
    assert client.post(f"/api/v1/grievances/{g_sens['grievance_id']}/escalate", headers=water_hdr).status_code == 403
    assert client.post(f"/api/v1/grievances/{g_sens['grievance_id']}/escalate", headers=elec_std_hdr).status_code == 403
    # Ineligible RESOLVED grievance -> 409
    assert client.post(f"/api/v1/grievances/{g_closed['grievance_id']}/escalate", headers=water_hdr).status_code == 409

    # Authorized mock escalation succeeds (201)
    r_esc = client.post(f"/api/v1/grievances/{g_water['grievance_id']}/escalate", headers=water_hdr)
    assert r_esc.status_code == 201, r_esc.text
    esc = r_esc.json()
    assert esc["is_mock_dispatch"] is True
    assert esc["dispatch_outcome"] == "MOCK_DISPATCHED"
    assert esc["mock_webhook_id"] == d002_webhook
    assert esc["grievance_status_unchanged"] is True

    # Duplicate escalation prevented (409)
    assert client.post(f"/api/v1/grievances/{g_water['grievance_id']}/escalate", headers=water_hdr).status_code == 409

    # Sensitive grievance escalation uses PROTECTED audit retention
    r_sens_esc = client.post(f"/api/v1/grievances/{g_sens['grievance_id']}/escalate", headers=elec_sens_hdr)
    assert r_sens_esc.status_code == 201

    # Concurrent duplicate escalation on a fresh grievance: exactly one 201-equivalent, one 409
    g_race = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Concurrent escalation race test",
        complaint_text="Two officers click escalate at the same moment.",
    )

    def _run_escalate(_idx: int) -> int:
        with sf() as session:
            u = db_user = session.get(User, users["officer_d002"].user_id)
            assert db_user is not None
            try:
                dispatch_mock_sla_escalation(session, user=u, grievance_id=g_race["grievance_id"])
                return 201
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(_run_escalate, [1, 2]))
    assert codes == [201, 409]

    # Verify persistence across a brand-new engine/session reload + zero grievance mutation + audit privacy
    reload_engine = create_db_engine(db_url)
    reload_sf = create_session_factory(reload_engine)
    try:
        with reload_sf() as db:
            escs = list(db.scalars(select(SlaEscalation)).all())
            assert len(escs) == 3
            assert all(e.is_mock_dispatch is True for e in escs)

            for gid in (g_water["grievance_id"], g_sens["grievance_id"], g_race["grievance_id"]):
                g_row = db.get(Grievance, gid)
                assert g_row is not None
                assert g_row.status in (GrievanceStatus.SUBMITTED.value, GrievanceStatus.UNDER_HUMAN_REVIEW.value)
                assert g_row.ai_auto_closed is False
                assert g_row.resolution_actor is None

            audits = list(db.scalars(select(AuditLog)).all())
            esc_audits = [a for a in audits if a.action == "SLA_ESCALATION_DISPATCHED"]
            deny_audits = [a for a in audits if a.action == "SLA_ACCESS_DENIED"]
            assert len(esc_audits) == 3
            assert len(deny_audits) >= 2
            sens_audits = [a for a in esc_audits if a.resource_id == g_sens["grievance_id"]]
            assert len(sens_audits) == 1
            assert sens_audits[0].retention_class == AuditRetentionClass.PROTECTED.value
            for a in audits:
                blob = f"{a.summary} {a.metadata_json}"
                assert "9876543210" not in blob
                assert "citizen@example.com" not in blob
    finally:
        reload_engine.dispose()


def test_migration_0010_downgrade_and_upgrade(tmp_path: Path) -> None:
    mig_db = tmp_path / "mig0010.db"
    cfg = _build_alembic_cfg(f"sqlite:///{mig_db.as_posix()}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0009_phase45_duplicate_detection")
    command.upgrade(cfg, "head")
