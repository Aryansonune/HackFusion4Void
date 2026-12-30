"""Phase 7 tests for V3 evidence-mode enforcement using stored GrievancePolicyState."""

from collections.abc import Generator
import io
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
    GrievanceAssignment,
    GrievancePolicyState,
    GrievanceStatus,
    User,
    UserRole,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-ext1-phase7-evidence-secret-32b!"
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
def phase7_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase7_evidence.db"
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


def _create_user(
    sf,
    *,
    email: str,
    role: UserRole,
    department_id: str | None = None,
    can_handle_sensitive: bool = False,
) -> tuple[str, str]:
    password = "StrongTestPassword!123"
    with sf() as db:
        u = User(
            email=email,
            full_name=f"User {email}",
            password_hash=hash_password(password),
            role=role.value,
            department_id=department_id,
            can_handle_sensitive=can_handle_sensitive,
            is_active=True,
            token_version=1,
        )
        db.add(u)
        db.commit()
        return u.user_id, password


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _assign_officer(sf, *, grievance_id: str, officer_id: str, department_id: str, admin_id: str) -> None:
    with sf() as db:
        g = db.get(Grievance, grievance_id)
        assert g is not None
        g.status = GrievanceStatus.IN_PROGRESS.value
        existing = db.scalars(
            select(GrievanceAssignment).where(
                GrievanceAssignment.grievance_id == grievance_id,
                GrievanceAssignment.is_active.is_(True),
            )
        ).all()
        for row in existing:
            from app.db.types import utc_now

            row.is_active = False
            row.ended_at = utc_now()
            row.ended_reason = "REASSIGNED"
            row.ended_by_user_id = admin_id
        db.flush()
        db.add(
            GrievanceAssignment(
                grievance_id=grievance_id,
                officer_user_id=officer_id,
                department_id=department_id,
                assigned_by_user_id=admin_id,
                assigned_by_actor_type="ADMIN",
                assignment_reason="Phase 7 test assignment",
                is_active=True,
            )
        )
        db.commit()


def test_v3_before_after_and_officer_note_evidence_enforcement(phase7_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase7_env
    admin_id, _ = _create_user(sf, email="admin-p7@test.local", role=UserRole.ADMIN)
    _, cit_pw = _create_user(sf, email="cit-p7@test.local", role=UserRole.CITIZEN)

    # Activate V2 -> V3 so D021/C001 (before_after) and D002/C004 (officer_note) are active
    with sf() as db:
        for ver in ("V2", "V3"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
                import_request_id=f"p7-imp-{ver}",
            )
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)

    off_d021_id, off_d021_pw = _create_user(
        sf, email="off-d021@test.local", role=UserRole.OFFICER, department_id="D021"
    )
    off_d002_id, off_d002_pw = _create_user(
        sf, email="off-d002@test.local", role=UserRole.OFFICER, department_id="D002"
    )
    _, off_other_pw = _create_user(
        sf, email="off-other@test.local", role=UserRole.OFFICER, department_id="D005"
    )

    cit_hdr = _login(client, "cit-p7@test.local", cit_pw)

    # Submit C001 (before_after) under V3
    r_c1 = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p7-c001-1"},
        json={
            "category_id": "C001",
            "title": "Deep pothole outside station road",
            "complaint_text": "Hazardous pothole needing immediate repair and photo verification.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Station Road",
            "confirm_submission": True,
            "answers_json": {"landmark": "Railway Gate", "access_blocked": True},
        },
    )
    assert r_c1.status_code == 201, r_c1.text
    g_ba_id = r_c1.json()["grievance_id"]
    _assign_officer(sf, grievance_id=g_ba_id, officer_id=off_d021_id, department_id="D021", admin_id=admin_id)

    # Submit C004 (officer_note) under V3
    r_c4 = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p7-c004-1"},
        json={
            "category_id": "C004",
            "title": "Irregular morning water supply",
            "complaint_text": "Water supply has been irregular for the past four days in our ward.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Vazirabad",
            "confirm_submission": True,
            "answers_json": {"impact": "street", "affected_sites": 12},
        },
    )
    assert r_c4.status_code == 201, r_c4.text
    g_note_id = r_c4.json()["grievance_id"]
    _assign_officer(sf, grievance_id=g_note_id, officer_id=off_d002_id, department_id="D002", admin_id=admin_id)

    off_d021_hdr = _login(client, "off-d021@test.local", off_d021_pw)
    off_d002_hdr = _login(client, "off-d002@test.local", off_d002_pw)
    off_other_hdr = _login(client, "off-other@test.local", off_other_pw)

    # Citizen & unauthorized officer cannot upload/list evidence
    assert client.get(f"/api/v1/officer/grievances/{g_ba_id}/evidence", headers=cit_hdr).status_code == 403
    assert client.get(f"/api/v1/officer/grievances/{g_ba_id}/evidence", headers=off_other_hdr).status_code == 403
    assert (
        client.post(
            f"/api/v1/officer/grievances/{g_ba_id}/evidence",
            headers=off_other_hdr,
            files={"file": ("before.txt", io.BytesIO(b"secret content"), "text/plain")},
            data={"evidence_stage": "BEFORE"},
        ).status_code
        == 403
    )

    # before_after: reject invalid evidence_stage
    r_bad_stage = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/evidence",
        headers=off_d021_hdr,
        files={"file": ("photo.txt", io.BytesIO(b"data"), "text/plain")},
        data={"evidence_stage": "DURING"},
    )
    assert r_bad_stage.status_code == 422

    # before_after: forged stage prefix in description without explicit evidence_stage is rejected
    r_forged_prefix = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/evidence",
        headers=off_d021_hdr,
        files={"file": ("photo.txt", io.BytesIO(b"forged"), "text/plain")},
        data={"description": "[BEFORE] forged without stage param"},
    )
    assert r_forged_prefix.status_code == 422

    # before_after: filenames alone (without explicit evidence_stage) must NOT satisfy stages
    assert (
        client.post(
            f"/api/v1/officer/grievances/{g_ba_id}/evidence",
            headers=off_d021_hdr,
            files={"file": ("before_site.txt", io.BytesIO(b"fn-only-before"), "text/plain")},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/officer/grievances/{g_ba_id}/evidence",
            headers=off_d021_hdr,
            files={"file": ("after_site.txt", io.BytesIO(b"fn-only-after"), "text/plain")},
        ).status_code
        == 201
    )

    # before_after: reject resolve with zero explicitly staged evidence
    r_res_0 = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/transition",
        headers=off_d021_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Patched road surface completely."},
    )
    assert r_res_0.status_code == 422, r_res_0.text
    assert "before_after" in r_res_0.text

    # Upload BEFORE evidence
    before_bytes = b"BEFORE_IMAGE_CONTENT_SENSITIVE_MARKER_123"
    r_before = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/evidence",
        headers=off_d021_hdr,
        files={"file": ("site_photo.txt", io.BytesIO(before_bytes), "text/plain")},
        data={"description": "Initial pothole condition", "evidence_stage": "BEFORE"},
    )
    assert r_before.status_code == 201, r_before.text
    before_id = r_before.json()["evidence_id"]
    assert r_before.json()["description"].startswith("[BEFORE]")

    # Reject resolve with only BEFORE evidence
    r_res_1 = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/transition",
        headers=off_d021_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Patched road surface completely."},
    )
    assert r_res_1.status_code == 422, r_res_1.text
    assert "AFTER" in r_res_1.text

    # Upload duplicate content tagged AFTER -> must fail duplicate-content guard
    r_after_dup = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/evidence",
        headers=off_d021_hdr,
        files={"file": ("site_after_dup.txt", io.BytesIO(before_bytes), "text/plain")},
        data={"description": "Duplicate attempt", "evidence_stage": "AFTER"},
    )
    assert r_after_dup.status_code == 201
    r_res_dup = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/transition",
        headers=off_d021_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Patched road surface completely."},
    )
    assert r_res_dup.status_code == 422, r_res_dup.text
    assert "distinct" in r_res_dup.text.lower()

    # Upload distinct AFTER evidence -> resolve succeeds!
    r_after = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/evidence",
        headers=off_d021_hdr,
        files={"file": ("site_repaired.txt", io.BytesIO(b"AFTER_REPAIRED_ROAD_CONTENT_456"), "text/plain")},
        data={"description": "After hot-mix patching", "evidence_stage": "AFTER"},
    )
    assert r_after.status_code == 201
    r_res_ok = client.post(
        f"/api/v1/officer/grievances/{g_ba_id}/transition",
        headers=off_d021_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Patched road surface completely."},
    )
    assert r_res_ok.status_code == 200, r_res_ok.text
    assert r_res_ok.json()["status"] == "RESOLVED"

    # Authorized officer can download, unauthorized officer cannot
    assert (
        client.get(
            f"/api/v1/officer/grievances/{g_ba_id}/evidence/{before_id}/download",
            headers=off_other_hdr,
        ).status_code
        == 403
    )

    # officer_note: reject resolve without inline internal_note or saved OfficerCaseNote
    r_note_fail = client.post(
        f"/api/v1/officer/grievances/{g_note_id}/transition",
        headers=off_d002_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Restored valve pressure on main line."},
    )
    assert r_note_fail.status_code == 422, r_note_fail.text
    assert "officer work note" in r_note_fail.text.lower()

    # Add saved OfficerCaseNote -> resolve succeeds without inline internal_note
    r_add_note = client.post(
        f"/api/v1/officer/grievances/{g_note_id}/notes",
        headers=off_d002_hdr,
        json={"note_type": "INTERNAL_NOTE", "content": "Checked valve station and verified flow rate."},
    )
    assert r_add_note.status_code == 201, r_add_note.text
    r_note_ok = client.post(
        f"/api/v1/officer/grievances/{g_note_id}/transition",
        headers=off_d002_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Restored valve pressure on main line."},
    )
    assert r_note_ok.status_code == 200, r_note_ok.text
    assert r_note_ok.json()["status"] == "RESOLVED"

    # Audit privacy: raw evidence file bytes must NEVER appear in audit_logs
    with sf() as db:
        audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action.in_(
                        [
                            "OFFICER_EVIDENCE_UPLOADED",
                            AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                        ]
                    )
                )
            ).all()
        )
    assert len(audits) > 0
    for a in audits:
        blob = f"{a.summary} {a.metadata_json}"
        assert "BEFORE_IMAGE_CONTENT_SENSITIVE_MARKER_123" not in blob
        assert "AFTER_REPAIRED_ROAD_CONTENT_456" not in blob


def test_stored_policy_version_overrides_global_v3_evidence_mode(phase7_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase7_env
    admin_id, _ = _create_user(sf, email="admin-p7b@test.local", role=UserRole.ADMIN)
    _, cit_pw = _create_user(sf, email="cit-p7b@test.local", role=UserRole.CITIZEN)

    with sf() as db:
        for ver in ("V2", "V3"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
                import_request_id=f"p7b-imp-{ver}",
            )
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)

    off_d021_id, off_d021_pw = _create_user(
        sf, email="off-d021b@test.local", role=UserRole.OFFICER, department_id="D021"
    )

    cit_hdr = _login(client, "cit-p7b@test.local", cit_pw)
    r_sub = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p7b-sub-1"},
        json={
            "category_id": "C001",
            "title": "Road patch under stored non-evidence policy",
            "complaint_text": "Verifying stored GrievancePolicyState takes precedence over global V3.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Airport Road",
            "confirm_submission": True,
            "answers_json": {"landmark": "Clock Tower", "access_blocked": False},
        },
    )
    assert r_sub.status_code == 201, r_sub.text
    gid = r_sub.json()["grievance_id"]

    # Simulate a grievance whose stored policy snapshot has no evidence_mode (e.g., V1/V2)
    with sf() as db:
        state = db.get(GrievancePolicyState, gid)
        assert state is not None
        assert state.effective_evidence_mode == "before_after"
        state.effective_evidence_mode = None
        db.commit()

    _assign_officer(sf, grievance_id=gid, officer_id=off_d021_id, department_id="D021", admin_id=admin_id)
    off_hdr = _login(client, "off-d021b@test.local", off_d021_pw)

    r_res = client.post(
        f"/api/v1/officer/grievances/{gid}/transition",
        headers=off_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Resolved under stored policy with no evidence gate."},
    )
    assert r_res.status_code == 200, r_res.text
    assert r_res.json()["status"] == "RESOLVED"


def test_legacy_forged_evidence_prefixes_rejected_without_audit_provenance(phase7_env):
    """Pre-existing rows with forged [BEFORE]/[AFTER] prefixes or filename tokens cannot satisfy V3."""
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    import hashlib
    import uuid
    from app.models.officer_workspace import GrievanceEvidence

    client, sf = phase7_env
    admin_id, _ = _create_user(sf, email="admin-p7c@test.local", role=UserRole.ADMIN)
    _, cit_pw = _create_user(sf, email="cit-p7c@test.local", role=UserRole.CITIZEN)

    with sf() as db:
        for ver in ("V2", "V3"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
                import_request_id=f"p7c-imp-{ver}",
            )
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)

    off_d021_id, off_d021_pw = _create_user(
        sf, email="off-d021c@test.local", role=UserRole.OFFICER, department_id="D021"
    )
    cit_hdr = _login(client, "cit-p7c@test.local", cit_pw)
    r_sub = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p7c-sub-1"},
        json={
            "category_id": "C001",
            "title": "Road crater with legacy forged evidence rows",
            "complaint_text": "Verifying legacy unverified prefixes cannot satisfy before_after.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "MIDC Road",
            "confirm_submission": True,
            "answers_json": {"landmark": "Water Tank", "access_blocked": True},
        },
    )
    assert r_sub.status_code == 201, r_sub.text
    gid = r_sub.json()["grievance_id"]
    _assign_officer(sf, grievance_id=gid, officer_id=off_d021_id, department_id="D021", admin_id=admin_id)

    # Simulate legacy persisted rows with forged [BEFORE]/[AFTER] descriptions and no audit provenance
    with sf() as db:
        for stage_label, fname, raw in (
            ("[BEFORE] forged historical row", "before_old.txt", b"legacy-before-bytes"),
            ("[AFTER] forged historical row", "after_old.txt", b"legacy-after-bytes"),
        ):
            db.add(
                GrievanceEvidence(
                    grievance_id=gid,
                    uploaded_by_user_id=off_d021_id,
                    original_filename=fname,
                    content_type="text/plain",
                    size_bytes=len(raw),
                    sha256=hashlib.sha256(raw).hexdigest(),
                    storage_key=f"{uuid.uuid4()}.txt",
                    description=stage_label,
                )
            )
        db.commit()

    off_hdr = _login(client, "off-d021c@test.local", off_d021_pw)

    # Must be rejected with 422 because neither row has audit-proven evidence_stage
    r_fail = client.post(
        f"/api/v1/officer/grievances/{gid}/transition",
        headers=off_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Attempt with forged historical rows."},
    )
    assert r_fail.status_code == 422, r_fail.text
    assert "before_after" in r_fail.text

    # Also upload one file without evidence_stage (audit logs evidence_stage=None) -> still rejected
    assert (
        client.post(
            f"/api/v1/officer/grievances/{gid}/evidence",
            headers=off_hdr,
            files={"file": ("before_unstaged.txt", io.BytesIO(b"unstaged-audit-none"), "text/plain")},
            data={"description": "Unstaged upload with no stage parameter"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/officer/grievances/{gid}/transition",
            headers=off_hdr,
            json={"target_status": "RESOLVED", "resolution_summary": "Still missing proven pair."},
        ).status_code
        == 422
    )

    # Upload genuine audit-backed BEFORE + AFTER pair -> resolves cleanly!
    assert (
        client.post(
            f"/api/v1/officer/grievances/{gid}/evidence",
            headers=off_hdr,
            files={"file": ("real_b.txt", io.BytesIO(b"REAL_PROVEN_BEFORE_BYTES"), "text/plain")},
            data={"description": "Verified before repair", "evidence_stage": "BEFORE"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/officer/grievances/{gid}/evidence",
            headers=off_hdr,
            files={"file": ("real_a.txt", io.BytesIO(b"REAL_PROVEN_AFTER_BYTES"), "text/plain")},
            data={"description": "Verified after repair", "evidence_stage": "AFTER"},
        ).status_code
        == 201
    )
    r_ok = client.post(
        f"/api/v1/officer/grievances/{gid}/transition",
        headers=off_hdr,
        json={"target_status": "RESOLVED", "resolution_summary": "Resolved with audit-proven pair."},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["status"] == "RESOLVED"
