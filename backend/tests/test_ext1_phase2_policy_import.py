"""Phase 2 tests for Extension 1 CSV import, strict validation, invalid_V3 fixtures, idempotency, and RBAC."""

from collections.abc import Generator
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
    PolicyCategory,
    PolicyDepartment,
    PolicyField,
    PolicyLocalRule,
    PolicyVersion,
    PolicyVersionStatus,
    User,
    UserRole,
)
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-ext1-phase2-policy-import-secret-32b!"
OFFICIAL_ZIP_EXTRACTED = Path(
    r"C:\Users\DELL\.gemini\antigravity\brain\2a0374b9-e457-4eda-970f-0759ff3cd622\scratch\policy_updates_extracted"
)


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _load_official_folder(folder: Path, *, category_override: Path | None = None) -> dict[str, bytes]:
    return {
        "department_directory": (folder / "department_directory.csv").read_bytes(),
        "fields": (folder / "fields.csv").read_bytes(),
        "grievance_category_master": (
            category_override if category_override is not None else folder / "grievance_category_master.csv"
        ).read_bytes(),
        "local_rules": (folder / "local_rules.csv").read_bytes(),
    }


@pytest.fixture()
def phase2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase2_import.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with sf() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, sf
    finally:
        client.close()
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine.dispose()


def _login_as(client: TestClient, sf, *, email: str, role: UserRole) -> None:
    password = "StrongTestPassword!123"
    with sf() as db:
        db.add(
            User(
                email=email,
                full_name=f"User {role.value}",
                password_hash=hash_password(password),
                role=role.value,
                department_id="D001" if role == UserRole.OFFICER else None,
                can_handle_sensitive=False,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text


def test_official_v2_v3_v4_snapshots_import_and_idempotency(phase2_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase2_env
    _login_as(client, sf, email="admin-p2@example.invalid", role=UserRole.ADMIN)

    expected = {
        "V2": (28, 4, 40, 160),
        "V3": (28, 6, 50, 200),
        "V4": (28, 8, 60, 240),
    }

    for ver_code, (n_dept, n_fld, n_cat, n_lr) in expected.items():
        data = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver_code)
        res = client.post(
            "/api/v1/admin/policies/import",
            data={"version_code": ver_code, "import_request_id": f"req-{ver_code}-1"},
            files={
                "department_directory": ("department_directory.csv", data["department_directory"], "text/csv"),
                "fields": ("fields.csv", data["fields"], "text/csv"),
                "grievance_category_master": (
                    "grievance_category_master.csv",
                    data["grievance_category_master"],
                    "text/csv",
                ),
                "local_rules": ("local_rules.csv", data["local_rules"], "text/csv"),
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["status"] == "VALIDATED"
        assert body["version_code"] == ver_code
        assert body["idempotent_replay"] is False
        assert body["active_version_code"] == "V1"
        assert body["counts"] == {
            "departments": n_dept,
            "fields": n_fld,
            "categories": n_cat,
            "local_rules": n_lr,
        }

        # Idempotent replay with same request_id + same content
        replay = client.post(
            "/api/v1/admin/policies/import",
            data={"version_code": ver_code, "import_request_id": f"req-{ver_code}-1"},
            files={
                "department_directory": ("department_directory.csv", data["department_directory"], "text/csv"),
                "fields": ("fields.csv", data["fields"], "text/csv"),
                "grievance_category_master": (
                    "grievance_category_master.csv",
                    data["grievance_category_master"],
                    "text/csv",
                ),
                "local_rules": ("local_rules.csv", data["local_rules"], "text/csv"),
            },
        )
        assert replay.status_code == 200
        assert replay.json()["idempotent_replay"] is True

    # Verify V1 remains ACTIVE and string IDs (e.g. C001, D001) are preserved
    with sf() as db:
        active = db.scalar(
            select(PolicyVersion).where(PolicyVersion.status == PolicyVersionStatus.ACTIVE.value)
        )
        assert active is not None and active.version_code == "V1"
        v2 = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V2"))
        assert v2 is not None and v2.status == PolicyVersionStatus.VALIDATED.value
        c001 = db.scalar(
            select(PolicyCategory).where(
                PolicyCategory.policy_version_id == v2.version_id,
                PolicyCategory.category_id == "C001",
            )
        )
        assert c001 is not None and c001.responsible_department_id == "D021"


@pytest.mark.parametrize(
    ("fixture_name", "expected_code", "expected_record_id"),
    [
        ("duplicate_id.csv", "DUPLICATE_CATEGORY_ID", "C001"),
        ("unknown_department.csv", "UNKNOWN_DEPARTMENT", "C008"),
        ("unknown_field.csv", "UNKNOWN_FIELD", "C007"),
        ("unsafe_closure.csv", "UNSAFE_PROTECTED_CLOSURE", "C017"),
    ],
)
def test_official_invalid_v3_fixtures_rejected_atomically(
    phase2_env,
    fixture_name: str,
    expected_code: str,
    expected_record_id: str,
):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase2_env
    _login_as(client, sf, email="admin-inv@example.invalid", role=UserRole.ADMIN)

    data = _load_official_folder(
        OFFICIAL_ZIP_EXTRACTED / "V3",
        category_override=OFFICIAL_ZIP_EXTRACTED / "invalid_V3" / fixture_name,
    )
    res = client.post(
        "/api/v1/admin/policies/import",
        data={"version_code": "V3"},
        files={
            "department_directory": ("department_directory.csv", data["department_directory"], "text/csv"),
            "fields": ("fields.csv", data["fields"], "text/csv"),
            "grievance_category_master": ("grievance_category_master.csv", data["grievance_category_master"], "text/csv"),
            "local_rules": ("local_rules.csv", data["local_rules"], "text/csv"),
        },
    )
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert detail["status"] == "REJECTED"
    assert detail["active_version_code"] == "V1"
    assert any(
        err["error_code"] == expected_code and err["record_id"] == expected_record_id
        for err in detail["errors"]
    )

    with sf() as db:
        assert db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V3")) is None
        assert db.scalar(select(func.count()).select_from(PolicyDepartment)) == 0
        assert db.scalar(select(func.count()).select_from(PolicyCategory)) == 0


def test_csv_header_type_range_duplicate_local_rule_and_rbac(phase2_env):
    client, sf = phase2_env

    # Non-admin blocked
    _login_as(client, sf, email="cit-p2@example.invalid", role=UserRole.CITIZEN)
    forbidden = client.get("/api/v1/admin/policies")
    assert forbidden.status_code == 403

    client.cookies.clear()
    _login_as(client, sf, email="admin-edge@example.invalid", role=UserRole.ADMIN)

    dept_ok = (
        "\ufeffdepartment_id,department_name,service_scope,jurisdiction_type,jurisdiction_mapping,"
        "contact_email_demo,contact_channel,mock_webhook_id,is_real_contact,notes\n"
        "D001,PWD,Roads,District,All,a@b.invalid,Mock,WH1,False,note\n"
    ).encode("utf-8")
    fields_bad = (
        "\ufefffield_id,prompt,type,constraint\n"
        "affected_sites,Count,integer,50..10\n"
        "impact,Impact,enum,onlyone\n"
    ).encode("utf-8")
    cat_bad_header = (
        "\ufeffcategory_id,category,subcategory,responsible_department_id,responsible_department,"
        "default_assignee,sla_days,sensitive,identity_hiding,default_priority,auto_resolution_allowed,"
        "policy_note,required_fields,extra_col\n"
        "C001,Roads,Potholes,D001,PWD,Officer,3,False,False,HIGH,True,note,affected_sites,extra\n"
    ).encode("utf-8")
    cat_valid_header = (
        "\ufeffcategory_id,category,subcategory,responsible_department_id,responsible_department,"
        "default_assignee,sla_days,sensitive,identity_hiding,default_priority,auto_resolution_allowed,"
        "policy_note,required_fields\n"
        "C001,Roads,Potholes,D001,PWD,Officer,0,False,False,HIGH,True,note,affected_sites\n"
    ).encode("utf-8")
    lr_bad = (
        "\ufeffcategory_id,taluka,department_id,sla_days,require_review\n"
        "C001,Nanded,D001,3,False\n"
        "C001,Nanded,D001,2,True\n"
    ).encode("utf-8")

    with sf() as db:
        header_err = import_policy_snapshot(
            db,
            version_code="V2",
            department_directory_bytes=dept_ok,
            fields_bytes=fields_bad,
            category_master_bytes=cat_bad_header,
            local_rules_bytes=lr_bad,
        )
        assert header_err.status == "REJECTED"
        assert {e.error_code for e in header_err.errors} == {"UNKNOWN_COLUMN"}

        out = import_policy_snapshot(
            db,
            version_code="V2",
            department_directory_bytes=dept_ok,
            fields_bytes=fields_bad,
            category_master_bytes=cat_valid_header,
            local_rules_bytes=lr_bad,
        )
        assert out.status == "REJECTED"
        codes = {e.error_code for e in out.errors}
        assert {
            "INVALID_INTEGER_RANGE",
            "INVALID_ENUM_DEFINITION",
            "NONPOSITIVE_SLA",
            "DUPLICATE_LOCAL_RULE",
        }.issubset(codes)


def test_postgresql_phase2_valid_and_invalid_import_rollback():
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")
    db_url = settings.database_url
    if not db_url or not db_url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL is not configured.")

    engine = create_db_engine(db_url)
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            sf = create_session_factory(conn)
            with sf() as db:
                # 1. Invalid V3 must reject cleanly without modifying V1
                inv = _load_official_folder(
                    OFFICIAL_ZIP_EXTRACTED / "V3",
                    category_override=OFFICIAL_ZIP_EXTRACTED / "invalid_V3" / "unsafe_closure.csv",
                )
                rej = import_policy_snapshot(
                    db,
                    version_code="V3",
                    department_directory_bytes=inv["department_directory"],
                    fields_bytes=inv["fields"],
                    category_master_bytes=inv["grievance_category_master"],
                    local_rules_bytes=inv["local_rules"],
                )
                assert rej.status == "REJECTED"
                assert rej.active_version_code == "V1"
                assert any(e.error_code == "UNSAFE_PROTECTED_CLOSURE" for e in rej.errors)

                # 2. Valid V2 imports cleanly inside rolled-back PG transaction
                v2_data = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V2")
                ok = import_policy_snapshot(
                    db,
                    version_code="V2",
                    department_directory_bytes=v2_data["department_directory"],
                    fields_bytes=v2_data["fields"],
                    category_master_bytes=v2_data["grievance_category_master"],
                    local_rules_bytes=v2_data["local_rules"],
                    import_request_id="pg-test-v2-1",
                )
                assert ok.status == "VALIDATED"
                assert ok.counts.categories == 40
                assert ok.counts.local_rules == 160
                assert ok.active_version_code == "V1"
        finally:
            tx.rollback()
    engine.dispose()


def test_concurrent_identical_and_conflicting_imports_sqlite(phase2_env):
    from concurrent.futures import ThreadPoolExecutor

    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase2_env
    _login_as(client, sf, email="admin-conc@example.invalid", role=UserRole.ADMIN)
    v2_data = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V2")

    def _post_v2():
        return client.post(
            "/api/v1/admin/policies/import",
            data={"version_code": "V2", "import_request_id": "conc-v2-req"},
            files={
                "department_directory": ("department_directory.csv", v2_data["department_directory"], "text/csv"),
                "fields": ("fields.csv", v2_data["fields"], "text/csv"),
                "grievance_category_master": (
                    "grievance_category_master.csv",
                    v2_data["grievance_category_master"],
                    "text/csv",
                ),
                "local_rules": ("local_rules.csv", v2_data["local_rules"], "text/csv"),
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_post_v2)
        f2 = pool.submit(_post_v2)
        r1, r2 = f1.result(), f2.result()

    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    b1, b2 = r1.json(), r2.json()
    assert b1["version_id"] == b2["version_id"]
    assert sorted([b1["idempotent_replay"], b2["idempotent_replay"]]) == [False, True]

    # Case B: Same import_request_id with different content (V3) -> 409 Conflict
    v3_data = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V3")
    conflict_req = client.post(
        "/api/v1/admin/policies/import",
        data={"version_code": "V3", "import_request_id": "conc-v2-req"},
        files={
            "department_directory": ("department_directory.csv", v3_data["department_directory"], "text/csv"),
            "fields": ("fields.csv", v3_data["fields"], "text/csv"),
            "grievance_category_master": (
                "grievance_category_master.csv",
                v3_data["grievance_category_master"],
                "text/csv",
            ),
            "local_rules": ("local_rules.csv", v3_data["local_rules"], "text/csv"),
        },
    )
    assert conflict_req.status_code == 409

    # Case D: Different request ID, same version_code V2 with different content -> 409 Conflict
    conflict_ver = client.post(
        "/api/v1/admin/policies/import",
        data={"version_code": "V2", "import_request_id": "other-req"},
        files={
            "department_directory": ("department_directory.csv", v3_data["department_directory"], "text/csv"),
            "fields": ("fields.csv", v3_data["fields"], "text/csv"),
            "grievance_category_master": (
                "grievance_category_master.csv",
                v3_data["grievance_category_master"],
                "text/csv",
            ),
            "local_rules": ("local_rules.csv", v3_data["local_rules"], "text/csv"),
        },
    )
    assert conflict_ver.status_code == 409

    # Verify zero duplicate child rows & V1 still ACTIVE
    with sf() as db:
        assert db.scalar(select(func.count()).select_from(PolicyVersion)) == 2
        assert db.scalar(select(func.count()).select_from(PolicyDepartment)) == 28
        assert db.scalar(select(func.count()).select_from(PolicyField)) == 4
        assert db.scalar(select(func.count()).select_from(PolicyCategory)) == 40
        assert db.scalar(select(func.count()).select_from(PolicyLocalRule)) == 160
        active = db.scalar(
            select(PolicyVersion).where(PolicyVersion.status == PolicyVersionStatus.ACTIVE.value)
        )
        assert active is not None and active.version_code == "V1"


def test_postgresql_concurrent_identical_imports():
    from concurrent.futures import ThreadPoolExecutor

    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")
    db_url = settings.database_url
    if not db_url or not db_url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL is not configured.")

    v4_data = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / "V4")
    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    test_ver_code = "V99"
    test_req_id = "pg-conc-v99-req"

    def _run_import():
        with sf() as db:
            return import_policy_snapshot(
                db,
                version_code=test_ver_code,
                department_directory_bytes=v4_data["department_directory"],
                fields_bytes=v4_data["fields"],
                category_master_bytes=v4_data["grievance_category_master"],
                local_rules_bytes=v4_data["local_rules"],
                import_request_id=test_req_id,
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_run_import)
            f2 = pool.submit(_run_import)
            r1, r2 = f1.result(), f2.result()

        assert r1.status == "VALIDATED" and r2.status == "VALIDATED"
        assert r1.version_id == r2.version_id
        assert sorted([r1.idempotent_replay, r2.idempotent_replay]) == [False, True]
        assert r1.active_version_code == "V1"
    finally:
        with sf() as db:
            existing = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == test_ver_code))
            if existing is not None:
                db.delete(existing)
                db.commit()
        engine.dispose()
