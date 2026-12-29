"""Phase 3 Increment 2 tests for Categories and Departments Read APIs."""

from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.api.deps import get_db
from app.config import ROOT_DIR, settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, create_access_token
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import DepartmentDirectory, GrievanceCategoryMaster, User, UserRole
from app.services.auth_service import bootstrap_admin_user
from app.services.category_policy import (
    build_policy_from_record,
    requires_human_review_clause,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNTHETIC_DATA_DIR = ROOT_DIR / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-phase3-increment2-jwt-secret-key-32bytes!"

CITIZEN_CATEGORY_KEYS = {
    "category_id",
    "category",
    "subcategory",
    "responsible_department_id",
    "responsible_department",
    "sla_days",
    "default_priority",
    "requires_human_review",
}
OFFICER_CATEGORY_KEYS = CITIZEN_CATEGORY_KEYS | {
    "default_assignee",
    "sensitive",
    "identity_hiding",
    "auto_resolution_allowed",
    "auto_close_allowed",
    "routing_mode",
    "policy_note",
}
ADMIN_CATEGORY_KEYS = OFFICER_CATEGORY_KEYS | {"ingested_at"}

CITIZEN_DEPARTMENT_KEYS = {
    "department_id",
    "department_name",
    "service_scope",
    "jurisdiction_type",
    "jurisdiction_mapping",
}
OFFICER_DEPARTMENT_KEYS = CITIZEN_DEPARTMENT_KEYS
ADMIN_DEPARTMENT_KEYS = OFFICER_DEPARTMENT_KEYS | {
    "contact_email_demo",
    "contact_channel",
    "mock_webhook_id",
    "is_real_contact",
    "notes",
    "ingested_at",
}


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def catalog_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provision an isolated migrated SQLite DB, ingested synthetic datasets, and users."""
    db_file = tmp_path / "increment2_catalog.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        ingest_datasets(db, SYNTHETIC_DATA_DIR)
        db.commit()

    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)

    try:
        with session_factory() as db:
            admin = bootstrap_admin_user(
                db,
                email="admin.inc2@example.invalid",
                full_name="Increment Two Admin",
                password="StrongAdminPassword!123",
            )
            admin_id = admin.user_id

        admin_login = client.post(
            "/api/v1/auth/login",
            json={
                "email": "admin.inc2@example.invalid",
                "password": "StrongAdminPassword!123",
            },
        )
        assert admin_login.status_code == 200
        admin_token = admin_login.json()["access_token"]

        officer_create = client.post(
            "/api/v1/admin/users",
            headers=_auth_header(admin_token),
            json={
                "email": "officer.d001@example.invalid",
                "full_name": "Department D001 Officer",
                "password": "OfficerPassword!123",
                "role": "OFFICER",
                "department_id": "D001",
                "can_handle_sensitive": False,
            },
        )
        assert officer_create.status_code == 201
        officer_login = client.post(
            "/api/v1/auth/login",
            json={
                "email": "officer.d001@example.invalid",
                "password": "OfficerPassword!123",
            },
        )
        assert officer_login.status_code == 200
        officer_token = officer_login.json()["access_token"]

        citizen_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "citizen.inc2@example.invalid",
                "full_name": "Citizen Tester",
                "password": "CitizenPassword!123",
            },
        )
        assert citizen_reg.status_code == 201
        citizen_id = citizen_reg.json()["user_id"]
        citizen_login = client.post(
            "/api/v1/auth/login",
            json={
                "email": "citizen.inc2@example.invalid",
                "password": "CitizenPassword!123",
            },
        )
        assert citizen_login.status_code == 200
        client.cookies.clear()
        citizen_token = citizen_login.json()["access_token"]

        yield {
            "client": client,
            "session_factory": session_factory,
            "db_url": db_url,
            "admin_id": admin_id,
            "admin_token": admin_token,
            "officer_token": officer_token,
            "citizen_id": citizen_id,
            "citizen_token": citizen_token,
        }
    finally:
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine.dispose()


def test_catalog_endpoints_require_valid_authentication(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    citizen_id: str = catalog_test_env["citizen_id"]
    session_factory = catalog_test_env["session_factory"]

    endpoints = [
        "/api/v1/categories",
        "/api/v1/categories/C001",
        "/api/v1/departments",
        "/api/v1/departments/D001",
    ]
    for path in endpoints:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=_auth_header("not-a-jwt")).status_code == 401

    expired, _ = create_access_token(
        user_id=citizen_id,
        role=UserRole.CITIZEN.value,
        token_version=1,
        secret_key=TEST_JWT_SECRET,
        expires_minutes=-1,
    )
    for path in endpoints:
        assert client.get(path, headers=_auth_header(expired)).status_code == 401

    stale_tv, _ = create_access_token(
        user_id=citizen_id,
        role=UserRole.CITIZEN.value,
        token_version=99,
        secret_key=TEST_JWT_SECRET,
    )
    for path in endpoints:
        assert client.get(path, headers=_auth_header(stale_tv)).status_code == 401

    with session_factory() as db:
        citizen = db.get(User, citizen_id)
        assert citizen is not None
        citizen.is_active = False
        db.commit()

    citizen_token: str = catalog_test_env["citizen_token"]
    for path in endpoints:
        assert client.get(path, headers=_auth_header(citizen_token)).status_code == 401


def test_three_role_projections_and_field_isolation(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    citizen_headers = _auth_header(catalog_test_env["citizen_token"])
    officer_headers = _auth_header(catalog_test_env["officer_token"])
    admin_headers = _auth_header(catalog_test_env["admin_token"])

    # Categories list & detail projections
    c_list = client.get("/api/v1/categories", headers=citizen_headers)
    assert c_list.status_code == 200
    c_body = c_list.json()
    assert c_body["total"] == 30
    assert len(c_body["items"]) == 30
    assert set(c_body["items"][0].keys()) == CITIZEN_CATEGORY_KEYS

    c_detail = client.get("/api/v1/categories/C010", headers=citizen_headers)
    assert c_detail.status_code == 200
    assert set(c_detail.json().keys()) == CITIZEN_CATEGORY_KEYS
    assert c_detail.json()["requires_human_review"] is True

    o_list = client.get("/api/v1/categories", headers=officer_headers)
    assert o_list.status_code == 200
    assert set(o_list.json()["items"][0].keys()) == OFFICER_CATEGORY_KEYS
    o_detail = client.get("/api/v1/categories/C010", headers=officer_headers)
    assert o_detail.status_code == 200
    assert set(o_detail.json().keys()) == OFFICER_CATEGORY_KEYS
    assert o_detail.json()["sensitive"] is True
    assert o_detail.json()["identity_hiding"] is True
    assert o_detail.json()["auto_close_allowed"] is False
    assert o_detail.json()["routing_mode"] == "HUMAN_REVIEW_REQUIRED"

    a_list = client.get("/api/v1/categories", headers=admin_headers)
    assert a_list.status_code == 200
    assert set(a_list.json()["items"][0].keys()) == ADMIN_CATEGORY_KEYS
    a_detail = client.get("/api/v1/categories/C010", headers=admin_headers)
    assert a_detail.status_code == 200
    assert set(a_detail.json().keys()) == ADMIN_CATEGORY_KEYS

    # Departments list & detail projections (Officer reads across all departments without contacts/notes)
    d_c_list = client.get("/api/v1/departments", headers=citizen_headers)
    assert d_c_list.status_code == 200
    assert d_c_list.json()["total"] == 20
    assert len(d_c_list.json()["items"]) == 20
    assert set(d_c_list.json()["items"][0].keys()) == CITIZEN_DEPARTMENT_KEYS

    d_c_detail = client.get("/api/v1/departments/D002", headers=citizen_headers)
    assert d_c_detail.status_code == 200
    assert set(d_c_detail.json().keys()) == CITIZEN_DEPARTMENT_KEYS

    d_o_list = client.get("/api/v1/departments", headers=officer_headers)
    assert d_o_list.status_code == 200
    assert d_o_list.json()["total"] == 20
    assert set(d_o_list.json()["items"][0].keys()) == OFFICER_DEPARTMENT_KEYS
    d_o_detail = client.get("/api/v1/departments/D002", headers=officer_headers)
    assert d_o_detail.status_code == 200
    assert set(d_o_detail.json().keys()) == OFFICER_DEPARTMENT_KEYS
    for forbidden in (
        "contact_email_demo",
        "contact_channel",
        "mock_webhook_id",
        "is_real_contact",
        "notes",
        "ingested_at",
    ):
        assert forbidden not in d_o_detail.json()

    d_a_list = client.get("/api/v1/departments", headers=admin_headers)
    assert d_a_list.status_code == 200
    assert set(d_a_list.json()["items"][0].keys()) == ADMIN_DEPARTMENT_KEYS
    d_a_detail = client.get("/api/v1/departments/D002", headers=admin_headers)
    assert d_a_detail.status_code == 200
    assert set(d_a_detail.json().keys()) == ADMIN_DEPARTMENT_KEYS
    assert d_a_detail.json()["mock_webhook_id"] == "MOCK-WEBHOOK-D002"
    assert d_a_detail.json()["is_real_contact"] is False


def test_citizen_cannot_probe_restricted_category_filters(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    citizen_headers = _auth_header(catalog_test_env["citizen_token"])
    officer_headers = _auth_header(catalog_test_env["officer_token"])

    for query in ("sensitive=true", "sensitive=false", "identity_hiding=true", "identity_hiding=false"):
        resp = client.get(f"/api/v1/categories?{query}", headers=citizen_headers)
        assert resp.status_code == 403

        officer_resp = client.get(f"/api/v1/categories?{query}", headers=officer_headers)
        assert officer_resp.status_code == 200


def test_exact_case_sensitive_id_matching_after_trimming(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    officer_headers = _auth_header(catalog_test_env["officer_token"])

    # Trimmed exact matches succeed
    assert client.get("/api/v1/categories/%20C001%20", headers=officer_headers).status_code == 200
    assert client.get("/api/v1/departments/%20D001%20", headers=officer_headers).status_code == 200

    # Lowercase IDs do NOT match
    c_lower = client.get("/api/v1/categories/c001", headers=officer_headers)
    assert c_lower.status_code == 404
    d_lower = client.get("/api/v1/departments/d001", headers=officer_headers)
    assert d_lower.status_code == 404

    # Filter responsible_department_id trims whitespace and enforces case sensitivity
    trimmed_filter = client.get(
        "/api/v1/categories?responsible_department_id=%20D002%20",
        headers=officer_headers,
    )
    assert trimmed_filter.status_code == 200
    assert trimmed_filter.json()["total"] == 3
    assert all(item["responsible_department_id"] == "D002" for item in trimmed_filter.json()["items"])

    lower_filter = client.get(
        "/api/v1/categories?responsible_department_id=d002",
        headers=officer_headers,
    )
    assert lower_filter.status_code == 200
    assert lower_filter.json()["total"] == 0

    # Blank or over-length IDs return 422
    assert client.get("/api/v1/categories/%20%20%20", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/departments/%20%20%20", headers=officer_headers).status_code == 422
    assert client.get(f"/api/v1/categories/{'C' * 33}", headers=officer_headers).status_code == 422
    assert client.get(f"/api/v1/departments/{'D' * 33}", headers=officer_headers).status_code == 422


def test_policy_derivation_delegates_across_all_boolean_combinations(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    session_factory = catalog_test_env["session_factory"]
    officer_headers = _auth_header(catalog_test_env["officer_token"])
    citizen_headers = _auth_header(catalog_test_env["citizen_token"])

    combos = [
        ("C_COMB_000", False, False, False),
        ("C_COMB_001", False, False, True),
        ("C_COMB_010", False, True, False),
        ("C_COMB_011", False, True, True),
        ("C_COMB_100", True, False, False),
        ("C_COMB_101", True, False, True),
        ("C_COMB_110", True, True, False),
        ("C_COMB_111", True, True, True),
    ]
    with session_factory() as db:
        for cat_id, sens, id_hide, auto_res in combos:
            db.add(
                GrievanceCategoryMaster(
                    category_id=cat_id,
                    category="Policy Matrix Test",
                    subcategory=f"S={sens},I={id_hide},A={auto_res}",
                    responsible_department_id="D001",
                    responsible_department="Public Works Department",
                    default_assignee="Duty Officer",
                    sla_days=3,
                    sensitive=sens,
                    identity_hiding=id_hide,
                    default_priority="HIGH",
                    auto_resolution_allowed=auto_res,
                    policy_note="Matrix test row",
                )
            )
        db.commit()

        # Verify SQL predicate helper matches build_policy_from_record for every combination
        review_true_ids = {
            r.category_id
            for r in db.query(GrievanceCategoryMaster).filter(requires_human_review_clause(True)).all()
        }
        review_false_ids = {
            r.category_id
            for r in db.query(GrievanceCategoryMaster).filter(requires_human_review_clause(False)).all()
        }
        for cat_id, sens, id_hide, auto_res in combos:
            row = db.get(GrievanceCategoryMaster, cat_id)
            assert row is not None
            policy = build_policy_from_record(row)

            o_resp = client.get(f"/api/v1/categories/{cat_id}", headers=officer_headers)
            assert o_resp.status_code == 200
            o_data = o_resp.json()
            assert o_data["requires_human_review"] is policy.requires_human_review
            assert o_data["auto_close_allowed"] is policy.auto_close_allowed
            assert o_data["routing_mode"] == policy.routing_mode

            c_resp = client.get(f"/api/v1/categories/{cat_id}", headers=citizen_headers)
            assert c_resp.status_code == 200
            assert c_resp.json()["requires_human_review"] is policy.requires_human_review

            if policy.requires_human_review:
                assert cat_id in review_true_ids
                assert cat_id not in review_false_ids
            else:
                assert cat_id in review_false_ids
                assert cat_id not in review_true_ids

    # Verify API filter requires_human_review matches derived flags
    true_list = client.get("/api/v1/categories?requires_human_review=true&limit=100", headers=citizen_headers)
    assert true_list.status_code == 200
    assert all(item["requires_human_review"] is True for item in true_list.json()["items"])
    true_ids = {item["category_id"] for item in true_list.json()["items"]}
    assert "C_COMB_001" not in true_ids
    assert {"C_COMB_000", "C_COMB_010", "C_COMB_011", "C_COMB_100", "C_COMB_101", "C_COMB_110", "C_COMB_111"}.issubset(true_ids)

    false_list = client.get("/api/v1/categories?requires_human_review=false&limit=100", headers=citizen_headers)
    assert false_list.status_code == 200
    assert all(item["requires_human_review"] is False for item in false_list.json()["items"])
    assert "C_COMB_001" in {item["category_id"] for item in false_list.json()["items"]}


def test_dataset_integrity_protected_fixtures_and_department_links(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    officer_headers = _auth_header(catalog_test_env["officer_token"])

    cats_resp = client.get("/api/v1/categories?limit=50", headers=officer_headers)
    assert cats_resp.status_code == 200
    cats = cats_resp.json()["items"]
    assert [c["category_id"] for c in cats] == [f"C{i:03d}" for i in range(1, 31)]

    depts_resp = client.get("/api/v1/departments?limit=50", headers=officer_headers)
    assert depts_resp.status_code == 200
    depts = depts_resp.json()["items"]
    assert [d["department_id"] for d in depts] == [f"D{i:03d}" for i in range(1, 21)]

    dept_ids = {d["department_id"] for d in depts}
    for cat in cats:
        assert cat["responsible_department_id"] in dept_ids
        if cat["category_id"] in {"C010", "C017", "C018", "C026", "C030"}:
            assert cat["sensitive"] is True
            assert cat["identity_hiding"] is True
            assert cat["requires_human_review"] is True
            assert cat["auto_close_allowed"] is False
            assert cat["routing_mode"] == "HUMAN_REVIEW_REQUIRED"


def test_filtering_pagination_wildcard_escaping_and_validation(catalog_test_env) -> None:
    client: TestClient = catalog_test_env["client"]
    session_factory = catalog_test_env["session_factory"]
    officer_headers = _auth_header(catalog_test_env["officer_token"])

    # Insert records with literal % and _ to test LIKE escaping
    with session_factory() as db:
        db.add(
            DepartmentDirectory(
                department_id="D_WILD",
                department_name="100% Solar_Grid Dept",
                service_scope="Renewable_Energy 100%",
                jurisdiction_type="Special-Zone",
                jurisdiction_mapping="Zone A",
                contact_email_demo="solar@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="MOCK-WILD",
                is_real_contact=False,
                notes="Wildcard test",
            )
        )
        db.flush()
        db.add(
            GrievanceCategoryMaster(
                category_id="C_WILD",
                category="Energy",
                subcategory="100% Solar_Grid outage",
                responsible_department_id="D_WILD",
                responsible_department="100% Solar_Grid Dept",
                default_assignee="Duty Officer",
                sla_days=2,
                sensitive=False,
                identity_hiding=False,
                default_priority="MEDIUM",
                auto_resolution_allowed=True,
                policy_note="Wildcard test",
            )
        )
        db.commit()

    # Literal % and _ searches must match only the wildcard test records
    c_pct = client.get("/api/v1/categories?search=100%25", headers=officer_headers)
    assert c_pct.status_code == 200
    assert [i["category_id"] for i in c_pct.json()["items"]] == ["C_WILD"]

    c_under = client.get("/api/v1/categories?search=Solar_Grid", headers=officer_headers)
    assert c_under.status_code == 200
    assert [i["category_id"] for i in c_under.json()["items"]] == ["C_WILD"]

    d_pct = client.get("/api/v1/departments?search=100%25", headers=officer_headers)
    assert d_pct.status_code == 200
    assert [i["department_id"] for i in d_pct.json()["items"]] == ["D_WILD"]

    # Case-insensitive exact category & jurisdiction_type filters
    cat_filter = client.get("/api/v1/categories?category=%20water%20supply%20", headers=officer_headers)
    assert cat_filter.status_code == 200
    assert cat_filter.json()["total"] == 3

    jur_filter = client.get("/api/v1/departments?jurisdiction_type=special-zone", headers=officer_headers)
    assert jur_filter.status_code == 200
    assert [i["department_id"] for i in jur_filter.json()["items"]] == ["D_WILD"]

    # Pagination
    page = client.get("/api/v1/categories?limit=5&offset=10", headers=officer_headers)
    assert page.status_code == 200
    page_body = page.json()
    assert page_body["total"] == 31
    assert page_body["limit"] == 5
    assert page_body["offset"] == 10
    assert [i["category_id"] for i in page_body["items"]] == ["C011", "C012", "C013", "C014", "C015"]

    beyond = client.get("/api/v1/departments?limit=10&offset=100", headers=officer_headers)
    assert beyond.status_code == 200
    assert beyond.json()["total"] == 21
    assert beyond.json()["items"] == []

    # Invalid pagination / blank non-search filters -> 422
    assert client.get("/api/v1/categories?limit=0", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/categories?limit=201", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/categories?offset=-1", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/categories?category=%20%20", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/categories?responsible_department_id=%20", headers=officer_headers).status_code == 422
    assert client.get("/api/v1/departments?jurisdiction_type=%20", headers=officer_headers).status_code == 422

    # Blank search is treated cleanly as no search filter
    blank_search = client.get("/api/v1/departments?search=%20%20", headers=officer_headers)
    assert blank_search.status_code == 200
    assert blank_search.json()["total"] == 21


def test_empty_catalog_tables_return_empty_lists_and_404_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "empty_catalog.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)

    def _override_get_db() -> Generator:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        with session_factory() as db:
            admin = bootstrap_admin_user(
                db,
                email="empty.admin@example.invalid",
                full_name="Empty DB Admin",
                password="StrongAdminPassword!123",
            )
            token, _ = create_access_token(
                user_id=admin.user_id,
                role=UserRole.ADMIN.value,
                token_version=admin.token_version,
                secret_key=TEST_JWT_SECRET,
            )

        headers = _auth_header(token)
        assert client.get("/api/v1/categories", headers=headers).json() == {
            "items": [],
            "total": 0,
            "limit": 50,
            "offset": 0,
        }
        assert client.get("/api/v1/departments", headers=headers).json() == {
            "items": [],
            "total": 0,
            "limit": 50,
            "offset": 0,
        }
        assert client.get("/api/v1/categories/C001", headers=headers).status_code == 404
        assert client.get("/api/v1/departments/D001", headers=headers).status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()