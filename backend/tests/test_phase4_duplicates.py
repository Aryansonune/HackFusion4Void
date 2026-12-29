"""Phase 4.5 tests: deterministic duplicate detection, explainability, human grouping, RBAC, and audit."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.ai.duplicate_detection import (
    GrievanceSignalSnapshot,
    compute_duplicate_similarity,
    extract_keywords,
)
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import AuditLog, DuplicateGroup, DuplicateGroupMember, Grievance, User, UserRole

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase45DuplicatesJwtSecretKey_WithStrongEntropy_123456"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def dup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase4_duplicates.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "auto_assignment_on_submit", False)
    monkeypatch.setattr(settings, "duplicate_similarity_threshold", 0.45)
    monkeypatch.setattr(settings, "duplicate_high_confidence_threshold", 0.75)
    monkeypatch.setattr(settings, "duplicate_time_window_days", 30)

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


def _seed_users(session_factory) -> dict[str, str]:
    pw_hash = hash_password("StrongDupPass!123")
    with session_factory() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.dup@nanded.demo.invalid",
            full_name="Dup Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        officer_d002 = User(
            user_id=str(uuid.uuid4()),
            email="officer.water.dup@nanded.demo.invalid",
            full_name="Water Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_d005_sens = User(
            user_id=str(uuid.uuid4()),
            email="officer.elec.sens@nanded.demo.invalid",
            full_name="Elec Sensitive Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        officer_d005_std = User(
            user_id=str(uuid.uuid4()),
            email="officer.elec.std@nanded.demo.invalid",
            full_name="Elec Standard Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        citizen = User(
            user_id=str(uuid.uuid4()),
            email="citizen.dup@nanded.demo.invalid",
            full_name="Citizen Dup",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, officer_d002, officer_d005_sens, officer_d005_std, citizen])
        db.commit()

        return {
            "admin": create_access_token(
                user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d002": create_access_token(
                user_id=officer_d002.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d005_sens": create_access_token(
                user_id=officer_d005_sens.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "officer_d005_std": create_access_token(
                user_id=officer_d005_std.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "citizen": create_access_token(
                user_id=citizen.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
        }


def _submit_grievance(
    client: TestClient,
    token: str,
    *,
    category_id: str,
    title: str,
    complaint_text: str,
    taluka: str = "Nanded",
    locality: str = "Waghala Ward 4",
    key: str | None = None,
) -> dict:
    resp = client.post(
        "/api/v1/grievances",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": key or f"dup-key-{uuid.uuid4()}",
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


def test_deterministic_scoring_missing_fields_and_time_window() -> None:
    base_time = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    target = GrievanceSignalSnapshot(
        grievance_id="g-1",
        category_id="C004",
        department_id="D002",
        broad_location_taluka="Nanded",
        broad_location_locality="Waghala Ward 4",
        title="No drinking water supply",
        complaint_text="Irregular drinking water pipeline valve leak in Waghala.",
        created_at=base_time,
    )
    exact_dup = GrievanceSignalSnapshot(
        grievance_id="g-2",
        category_id="C004",
        department_id="D002",
        broad_location_taluka="nanded",
        broad_location_locality="Waghala  Ward 4",
        title="No drinking water supply",
        complaint_text="Irregular drinking water pipeline valve leak in Waghala.",
        created_at=base_time + timedelta(days=1),
    )
    res_dup = compute_duplicate_similarity(target, exact_dup, time_window_days=30)
    assert res_dup.similarity_score > 0.95
    assert res_dup.confidence_band == "HIGH"
    assert "same_category:C004" in res_dup.matching_reasons
    assert "same_department:D002" in res_dup.matching_reasons
    assert "same_taluka_and_locality" in res_dup.matching_reasons
    assert any(r.startswith("shared_keywords:") for r in res_dup.matching_reasons)
    # Deterministic repeatability
    assert compute_duplicate_similarity(target, exact_dup, time_window_days=30) == res_dup

    # Missing fields safely handled without crashing or fabricating matches
    sparse = GrievanceSignalSnapshot(
        grievance_id="g-3",
        category_id=None,
        department_id=None,
        broad_location_taluka=None,
        broad_location_locality=None,
        title=None,
        complaint_text=None,
        created_at=base_time + timedelta(days=60),
    )
    res_sparse = compute_duplicate_similarity(target, sparse, time_window_days=30)
    assert res_sparse.similarity_score == 0.0
    assert res_sparse.confidence_band == "LOW"
    assert res_sparse.matching_reasons == ()

    # Unicode NFC normalization for Devanagari/accented tokens
    kw_nfc = extract_keywords("पाणी पुरवठा तक्रार", "Cafe\u0301 pipeline")
    kw_comp = extract_keywords("पाणी पुरवठा तक्रार", "Caf\u00e9 pipeline")
    assert kw_nfc == kw_comp


def test_detect_and_human_grouping_preserves_originals_and_audits(dup_env) -> None:
    client, sf = dup_env
    toks = _seed_users(sf)
    cit_hdr = {"Authorization": f"Bearer {toks['citizen']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}

    g1 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water pipeline leak Waghala",
        complaint_text="Main drinking water pipeline leaking near Waghala chowk 9876543210 citizen@example.com.",
    )
    g2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water pipeline leak at Waghala",
        complaint_text="Main drinking water pipeline leaking heavily near Waghala chowk for two days.",
    )
    g3 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Water pipeline leakage Waghala chowk",
        complaint_text="Drinking water pipeline still leaking near Waghala chowk causing water outage.",
    )
    g_other = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C001",
        title="Pothole repair required on Degloor road",
        complaint_text="Large pothole on highway causing traffic slowdown.",
        taluka="Degloor",
        locality="Bus Stand Road",
    )

    # 1. Detect duplicates (advisory only)
    r_det = client.post(
        f"/api/v1/grievances/{g1['grievance_id']}/duplicates/detect",
        headers=water_hdr,
        json={"time_window_days": 30, "similarity_threshold": 0.45},
    )
    assert r_det.status_code == 200, r_det.text
    det = r_det.json()
    assert det["advisory_only"] is True
    assert det["auto_action_taken"] is False
    cand_ids = [c["grievance_id"] for c in det["candidates"]]
    assert g2["grievance_id"] in cand_ids
    assert g3["grievance_id"] in cand_ids
    assert g_other["grievance_id"] not in cand_ids
    # Candidate projections must never leak citizen_user_id or complaint_text
    for cand in det["candidates"]:
        assert "citizen_user_id" not in cand
        assert "complaint_text" not in cand
        assert cand["similarity_score"] >= 0.45
        assert len(cand["matching_reasons"]) >= 1

    # 2. Citizen cannot run detection or create groups (403)
    assert client.post(f"/api/v1/grievances/{g1['grievance_id']}/duplicates/detect", headers=cit_hdr).status_code == 403
    assert client.post(
        "/api/v1/duplicate-groups",
        headers=cit_hdr,
        json={"primary_grievance_id": g1["grievance_id"], "duplicate_grievance_ids": [g2["grievance_id"]]},
    ).status_code == 403

    # 3. Self-grouping rejected (422)
    assert client.post(
        "/api/v1/duplicate-groups",
        headers=water_hdr,
        json={"primary_grievance_id": g1["grievance_id"], "duplicate_grievance_ids": [g1["grievance_id"]]},
    ).status_code == 422

    # 4. Authorized officer creates group with g1 (primary) + g2 (duplicate)
    r_grp = client.post(
        "/api/v1/duplicate-groups",
        headers=water_hdr,
        json={
            "primary_grievance_id": g1["grievance_id"],
            "duplicate_grievance_ids": [g2["grievance_id"]],
            "notes": "Confirmed same main pipeline rupture.",
        },
    )
    assert r_grp.status_code == 201, r_grp.text
    grp = r_grp.json()
    assert len(grp["members"]) == 2
    assert grp["department_id"] == "D002"

    # 5. Link g3 manually into existing OPEN group; duplicate link returns 409
    r_link = client.post(
        f"/api/v1/duplicate-groups/{grp['group_id']}/members",
        headers=water_hdr,
        json={"grievance_id": g3["grievance_id"]},
    )
    assert r_link.status_code == 201, r_link.text
    assert client.post(
        f"/api/v1/duplicate-groups/{grp['group_id']}/members",
        headers=water_hdr,
        json={"grievance_id": g3["grievance_id"]},
    ).status_code == 409

    # 6. Original grievances remain 100% intact (no auto-close, auto-reject, or merge)
    with sf() as db:
        for gid in (g1["grievance_id"], g2["grievance_id"], g3["grievance_id"]):
            row = db.get(Grievance, gid)
            assert row is not None
            assert row.status == "SUBMITTED"
            assert row.ai_auto_closed is False
            assert row.resolution_actor is None

        # Audit trail contains Phase 4.5 actions and ZERO citizen PII / raw complaint text
        audits = list(db.scalars(select(AuditLog)).all())
        actions = {a.action for a in audits}
        assert "DUPLICATE_DETECTION_RUN" in actions
        assert "DUPLICATE_GROUP_CREATED" in actions
        assert "DUPLICATE_GRIEVANCE_LINKED" in actions
        for a in audits:
            blob = f"{a.summary} {a.metadata_json}"
            assert "9876543210" not in blob
            assert "citizen@example.com" not in blob
            assert "Main drinking water pipeline" not in blob

    # 7. Admin can list and inspect group detail
    r_list = client.get("/api/v1/duplicate-groups", headers=admin_hdr)
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 1
    r_det_grp = client.get(f"/api/v1/duplicate-groups/{grp['group_id']}", headers=admin_hdr)
    assert r_det_grp.status_code == 200
    assert len(r_det_grp.json()["members"]) == 3


def test_rbac_department_isolation_and_sensitive_clearance(dup_env) -> None:
    client, sf = dup_env
    toks = _seed_users(sf)
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    elec_std_hdr = {"Authorization": f"Bearer {toks['officer_d005_std']}"}
    elec_sens_hdr = {"Authorization": f"Bearer {toks['officer_d005_sens']}"}

    # Sensitive electrical hazard grievance (D005 / C010)
    g_sens_1 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Exposed live wire near school gate",
        complaint_text="Dangerous exposed live electric wire hanging near primary school gate.",
    )
    g_sens_2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Live electric wire hanging near school",
        complaint_text="Exposed live wire near primary school gate needs urgent shutdown.",
    )

    # Water officer (different dept) denied (403)
    assert client.post(
        f"/api/v1/grievances/{g_sens_1['grievance_id']}/duplicates/detect",
        headers=water_hdr,
    ).status_code == 403

    # Standard D005 officer without sensitive clearance denied (403)
    assert client.post(
        f"/api/v1/grievances/{g_sens_1['grievance_id']}/duplicates/detect",
        headers=elec_std_hdr,
    ).status_code == 403

    # Cleared D005 officer succeeds and can group them
    r_ok = client.post(
        f"/api/v1/grievances/{g_sens_1['grievance_id']}/duplicates/detect",
        headers=elec_sens_hdr,
    )
    assert r_ok.status_code == 200
    assert any(c["grievance_id"] == g_sens_2["grievance_id"] for c in r_ok.json()["candidates"])

    r_grp = client.post(
        "/api/v1/duplicate-groups",
        headers=elec_sens_hdr,
        json={
            "primary_grievance_id": g_sens_1["grievance_id"],
            "duplicate_grievance_ids": [g_sens_2["grievance_id"]],
        },
    )
    assert r_grp.status_code == 201
    gid = r_grp.json()["group_id"]

    # Un-cleared same-dept officer cannot view sensitive group detail or see it in list
    assert client.get(f"/api/v1/duplicate-groups/{gid}", headers=elec_std_hdr).status_code == 403
    assert client.get("/api/v1/duplicate-groups", headers=elec_std_hdr).json()["total"] == 0

    # Cross-dept officer cannot list D005 groups
    assert client.get("/api/v1/duplicate-groups?department_id=D005", headers=water_hdr).status_code == 403

    # Verify denial audits were persisted
    with sf() as db:
        denials = list(
            db.scalars(select(AuditLog).where(AuditLog.action == "DUPLICATE_ACCESS_DENIED")).all()
        )
        assert len(denials) >= 4


def test_migration_0009_downgrade_and_upgrade(tmp_path: Path) -> None:
    mig_db = tmp_path / "mig0009.db"
    cfg = _build_alembic_cfg(f"sqlite:///{mig_db.as_posix()}")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0008_phase44_knowledge_rag")
    command.upgrade(cfg, "head")


def test_security_remediation_mixed_groups_existing_group_id_lock_retention_and_pii(dup_env) -> None:
    from app.models.audit_log import AuditRetentionClass
    from app.models.duplicate import DuplicateGroupStatus

    client, sf = dup_env
    toks = _seed_users(sf)
    admin_hdr = {"Authorization": f"Bearer {toks['admin']}"}
    water_hdr = {"Authorization": f"Bearer {toks['officer_d002']}"}
    elec_std_hdr = {"Authorization": f"Bearer {toks['officer_d005_std']}"}
    elec_sens_hdr = {"Authorization": f"Bearer {toks['officer_d005_sens']}"}

    # --- 1. PII-like token filtering in matching_reasons while preserving deterministic score ---
    base_time = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    g_pii_a = GrievanceSignalSnapshot(
        grievance_id="pii-1",
        category_id="C004",
        department_id="D002",
        broad_location_taluka="Nanded",
        broad_location_locality="Waghala",
        title="Water leak 9876543210 ABCDE1234F",
        complaint_text="Pipeline broken 9876543210 ABCDE1234F near Waghala.",
        created_at=base_time,
    )
    g_pii_b = GrievanceSignalSnapshot(
        grievance_id="pii-2",
        category_id="C004",
        department_id="D002",
        broad_location_taluka="Nanded",
        broad_location_locality="Waghala",
        title="Water leak 9876543210 ABCDE1234F",
        complaint_text="Pipeline broken 9876543210 ABCDE1234F near Waghala.",
        created_at=base_time,
    )
    pii_res = compute_duplicate_similarity(g_pii_a, g_pii_b, time_window_days=30)
    assert pii_res.similarity_score == 1.0
    reasons_blob = " ".join(pii_res.matching_reasons)
    assert "9876543210" not in reasons_blob
    assert "abcde1234f" not in reasons_blob.lower()

    # Only PII tokens shared -> redacted marker emitted
    g_only_pii_a = GrievanceSignalSnapshot(
        grievance_id="op-1",
        category_id=None,
        department_id=None,
        broad_location_taluka=None,
        broad_location_locality=None,
        title="9876543210",
        complaint_text="ABCDE1234F",
        created_at=base_time,
    )
    g_only_pii_b = GrievanceSignalSnapshot(
        grievance_id="op-2",
        category_id=None,
        department_id=None,
        broad_location_taluka=None,
        broad_location_locality=None,
        title="9876543210",
        complaint_text="ABCDE1234F",
        created_at=base_time + timedelta(days=40),
    )
    only_pii_res = compute_duplicate_similarity(g_only_pii_a, g_only_pii_b, time_window_days=30)
    assert only_pii_res.similarity_score == 0.25
    assert only_pii_res.matching_reasons == ("shared_keywords_redacted",)

    # --- 2. Setup grievances across departments & sensitivity ---
    # D005 non-sensitive (streetlights) vs sensitive (exposed live wire)
    g_d005_std_1 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C002",  # verify dept dynamically below
        title="Streetlight outage near Waghala chowk",
        complaint_text="Streetlight pole off near Waghala chowk market road.",
    )
    g_d005_std_2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C002",
        title="Streetlight outage Waghala market road",
        complaint_text="Streetlight pole still off near Waghala chowk market road.",
    )
    g_d002_1 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water leakage Waghala ward",
        complaint_text="Drinking water valve leaking heavily in Waghala ward 4.",
    )
    g_d002_2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C004",
        title="Drinking water leakage at Waghala ward",
        complaint_text="Drinking water valve leaking heavily in Waghala ward 4.",
    )
    g_d005_sens_1 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Exposed live wire near school gate",
        complaint_text="Dangerous exposed live electric wire near school gate.",
    )
    g_d005_sens_2 = _submit_grievance(
        client,
        toks["citizen"],
        category_id="C010",
        title="Exposed live electric wire near school",
        complaint_text="Dangerous exposed live electric wire near school gate.",
    )

    # --- 3. HIGH #3: Denied create_duplicate_group & link_grievance_to_group terminate cleanly (no SQLite lock deadlock) ---
    # Cross-dept denied create_duplicate_group
    r_deny_create_xdept = client.post(
        "/api/v1/duplicate-groups",
        headers=water_hdr,
        json={
            "primary_grievance_id": g_d005_sens_1["grievance_id"],
            "duplicate_grievance_ids": [g_d005_sens_2["grievance_id"]],
        },
    )
    assert r_deny_create_xdept.status_code == 403

    # Un-cleared same-dept officer denied create_duplicate_group on sensitive grievance
    r_deny_create_sens = client.post(
        "/api/v1/duplicate-groups",
        headers=elec_std_hdr,
        json={
            "primary_grievance_id": g_d005_sens_1["grievance_id"],
            "duplicate_grievance_ids": [g_d005_sens_2["grievance_id"]],
        },
    )
    assert r_deny_create_sens.status_code == 403

    # Admin creates a sensitive group (primary=D005 sensitive) -> un-cleared D005 officer denied linking a non-sensitive grievance
    r_sens_grp = client.post(
        "/api/v1/duplicate-groups",
        headers=elec_sens_hdr,
        json={
            "primary_grievance_id": g_d005_sens_1["grievance_id"],
            "duplicate_grievance_ids": [g_d005_sens_2["grievance_id"]],
        },
    )
    assert r_sens_grp.status_code == 201
    sens_group_id = r_sens_grp.json()["group_id"]

    r_deny_link_sens_primary = client.post(
        f"/api/v1/duplicate-groups/{sens_group_id}/members",
        headers=elec_std_hdr,
        json={"grievance_id": g_d005_std_1["grievance_id"]},
    )
    assert r_deny_link_sens_primary.status_code == 403

    # Cross-dept officer denied linking into D005 group
    r_deny_link_xdept = client.post(
        f"/api/v1/duplicate-groups/{sens_group_id}/members",
        headers=water_hdr,
        json={"grievance_id": g_d002_1["grievance_id"]},
    )
    assert r_deny_link_xdept.status_code == 403

    # --- 4. HIGH #1 & HIGH #2: Admin creates mixed-sensitivity + cross-department group ---
    r_mixed_grp = client.post(
        "/api/v1/duplicate-groups",
        headers=admin_hdr,
        json={
            "primary_grievance_id": g_d002_1["grievance_id"],
            "duplicate_grievance_ids": [g_d002_2["grievance_id"], g_d005_sens_1["grievance_id"]],
            "notes": "Admin mixed-sensitivity cross-department test group.",
        },
    )
    assert r_mixed_grp.status_code == 201
    mixed_group_id = r_mixed_grp.json()["group_id"]

    # Water officer (D002, un-cleared) MUST NOT see mixed_group_id in list, detail, link, or detect existing_group_id!
    assert client.get("/api/v1/duplicate-groups", headers=water_hdr).json()["total"] == 0
    assert client.get(f"/api/v1/duplicate-groups/{mixed_group_id}", headers=water_hdr).status_code == 403
    assert client.post(
        f"/api/v1/duplicate-groups/{mixed_group_id}/members",
        headers=water_hdr,
        json={"grievance_id": g_d002_2["grievance_id"]},
    ).status_code == 403

    r_det_water = client.post(
        f"/api/v1/grievances/{g_d002_1['grievance_id']}/duplicates/detect",
        headers=water_hdr,
        json={"similarity_threshold": 0.45},
    )
    assert r_det_water.status_code == 200
    g2_cand = next(
        c for c in r_det_water.json()["candidates"] if c["grievance_id"] == g_d002_2["grievance_id"]
    )
    assert g2_cand["existing_group_id"] is None

    # Admin CAN see existing_group_id
    r_det_admin = client.post(
        f"/api/v1/grievances/{g_d002_1['grievance_id']}/duplicates/detect",
        headers=admin_hdr,
        json={"similarity_threshold": 0.45},
    )
    assert r_det_admin.status_code == 200
    g2_cand_admin = next(
        c for c in r_det_admin.json()["candidates"] if c["grievance_id"] == g_d002_2["grievance_id"]
    )
    assert g2_cand_admin["existing_group_id"] == mixed_group_id

    # --- 5. MEDIUM #4: Sensitive grievances produce PROTECTED retention audits ---
    r_det_sens = client.post(
        f"/api/v1/grievances/{g_d005_sens_1['grievance_id']}/duplicates/detect",
        headers=elec_sens_hdr,
    )
    assert r_det_sens.status_code == 200

    with sf() as db:
        det_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "DUPLICATE_DETECTION_RUN",
                    AuditLog.resource_id == g_d005_sens_1["grievance_id"],
                )
            ).all()
        )
        assert len(det_audits) >= 1
        assert all(a.retention_class == AuditRetentionClass.PROTECTED.value for a in det_audits)

        grp_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "DUPLICATE_GROUP_CREATED",
                    AuditLog.resource_id == g_d002_1["grievance_id"],
                )
            ).all()
        )
        assert len(grp_audits) == 1
        # Mixed group contains sensitive D005 member -> MUST be PROTECTED retention
        assert grp_audits[0].retention_class == AuditRetentionClass.PROTECTED.value

        link_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == "DUPLICATE_GRIEVANCE_LINKED",
                    AuditLog.resource_id == g_d005_sens_1["grievance_id"],
                )
            ).all()
        )
        assert len(link_audits) >= 1
        assert all(a.retention_class == AuditRetentionClass.PROTECTED.value for a in link_audits)

        # Verify all 4 denials above persisted DUPLICATE_ACCESS_DENIED without deadlock
        denials = list(
            db.scalars(select(AuditLog).where(AuditLog.action == "DUPLICATE_ACCESS_DENIED")).all()
        )
        assert len(denials) >= 5

        # --- 6. CLOSED group rejects linking with 409 ---
        grp_row = db.get(DuplicateGroup, sens_group_id)
        assert grp_row is not None
        grp_row.status = DuplicateGroupStatus.CLOSED.value
        db.commit()

    r_closed = client.post(
        f"/api/v1/duplicate-groups/{sens_group_id}/members",
        headers=admin_hdr,
        json={"grievance_id": g_d005_std_2["grievance_id"]},
    )
    assert r_closed.status_code == 409

    # Original grievances remain untouched
    with sf() as db:
        for gid in (
            g_d002_1["grievance_id"],
            g_d002_2["grievance_id"],
            g_d005_sens_1["grievance_id"],
            g_d005_sens_2["grievance_id"],
        ):
            row = db.get(Grievance, gid)
            assert row is not None
            assert row.ai_auto_closed is False
            assert row.resolution_actor is None
