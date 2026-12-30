"""Phase 4.18 tests for persisted HttpOnly refresh tokens, rotation, reuse detection, and CSRF protection."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, text

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.main import app
from app.models import DepartmentDirectory, RefreshToken, User, UserRole
from app.services.auth_service import bootstrap_admin_user

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-phase418-refresh-jwt-secret-key-32bytes!"


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def refresh_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase418_refresh.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        db.add(
            DepartmentDirectory(
                department_id="D001",
                department_name="Water Supply & Sanitation",
                service_scope="Water supply",
                jurisdiction_type="Urban/Rural",
                jurisdiction_mapping="District-wide",
                contact_email_demo="water.demo@example.invalid",
                contact_channel="Demo Portal",
                mock_webhook_id="WH-DEMO-001",
                is_real_contact=False,
                notes="Test department",
            )
        )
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
        yield client, session_factory
    finally:
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine.dispose()


def _create_user(
    session_factory,
    *,
    email: str,
    role: UserRole,
    password: str = "StrongPass!123",
    department_id: str | None = None,
    is_active: bool = True,
) -> User:
    with session_factory() as db:
        if role == UserRole.ADMIN:
            return bootstrap_admin_user(
                db,
                email=email,
                full_name="Test Admin",
                password=password,
            )
        user = User(
            email=email,
            full_name=f"Test {role.value}",
            password_hash=hash_password(password),
            role=role.value,
            department_id=department_id,
            can_handle_sensitive=False,
            is_active=is_active,
            token_version=1,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def _login(client: TestClient, email: str, password: str = "StrongPass!123"):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_login_sets_httponly_refresh_cookie_and_persists_hashed_token(refresh_test_env):
    client, session_factory = refresh_test_env
    user = _create_user(session_factory, email="citizen1@example.invalid", role=UserRole.CITIZEN)

    res = _login(client, "citizen1@example.invalid")
    assert res.status_code == 200
    set_cookies = res.headers.get_list("set-cookie")
    refresh_cookie_headers = [h for h in set_cookies if h.startswith(f"{settings.refresh_cookie_name}=")]
    assert len(refresh_cookie_headers) == 1
    header_lower = refresh_cookie_headers[0].lower()
    assert "httponly" in header_lower
    assert "samesite=lax" in header_lower
    assert "path=/api/v1/auth" in header_lower

    raw_refresh = client.cookies.get(settings.refresh_cookie_name, path="/api/v1/auth")
    assert raw_refresh
    with session_factory() as db:
        rows = db.scalars(select(RefreshToken).where(RefreshToken.user_id == user.user_id)).all()
        assert len(rows) == 1
        assert rows[0].token_hash != raw_refresh
        assert len(rows[0].token_hash) == 64
        assert rows[0].revoked_at is None


def test_citizen_refresh_succeeds_after_access_cookie_cleared_or_expired(refresh_test_env):
    client, session_factory = refresh_test_env
    _create_user(session_factory, email="citizen2@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen2@example.invalid").status_code == 200

    # Simulate expired/missing access token while refresh cookie remains valid
    client.cookies.delete(settings.auth_cookie_name, path="/")
    assert client.get("/api/v1/auth/me").status_code == 401

    refresh_res = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:5173"},
    )
    assert refresh_res.status_code == 200
    body = refresh_res.json()
    assert body["access_token"]
    assert body["user"]["role"] == "CITIZEN"
    assert client.get("/api/v1/auth/me").status_code == 200


def test_officer_and_admin_retain_roles_and_department_after_refresh(refresh_test_env):
    client, session_factory = refresh_test_env
    _create_user(
        session_factory,
        email="officer1@example.invalid",
        role=UserRole.OFFICER,
        department_id="D001",
    )
    assert _login(client, "officer1@example.invalid").status_code == 200
    client.cookies.delete(settings.auth_cookie_name, path="/")
    res_officer = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert res_officer.status_code == 200
    assert res_officer.json()["user"]["role"] == "OFFICER"
    assert res_officer.json()["user"]["department_id"] == "D001"

    client.cookies.clear()
    _create_user(session_factory, email="admin1@example.invalid", role=UserRole.ADMIN)
    assert _login(client, "admin1@example.invalid").status_code == 200
    client.cookies.delete(settings.auth_cookie_name, path="/")
    res_admin = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert res_admin.status_code == 200
    assert res_admin.json()["user"]["role"] == "ADMIN"


def test_refresh_rotation_and_reuse_detection_revokes_session_chain(refresh_test_env):
    client, session_factory = refresh_test_env
    user = _create_user(session_factory, email="citizen3@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen3@example.invalid").status_code == 200
    first_raw = client.cookies.get(settings.refresh_cookie_name, path="/api/v1/auth")
    assert first_raw

    # First rotation succeeds and issues second refresh token
    r1 = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert r1.status_code == 200
    second_raw = client.cookies.get(settings.refresh_cookie_name, path="/api/v1/auth")
    assert second_raw and second_raw != first_raw

    # Replay stolen/old first_raw token -> reuse detected (401) and revokes second_raw too
    client.cookies.clear()
    replay = client.post(
        "/api/v1/auth/refresh",
        headers={
            "Origin": "http://localhost:5173",
            "Cookie": f"{settings.refresh_cookie_name}={first_raw}",
        },
    )
    assert replay.status_code == 401
    assert "reuse" in replay.json()["detail"].lower()

    with session_factory() as db:
        rows = db.scalars(select(RefreshToken).where(RefreshToken.user_id == user.user_id)).all()
        assert len(rows) == 2
        assert all(row.revoked_at is not None for row in rows)

    # Even the newer second_raw token is now rejected
    client.cookies.clear()
    after = client.post(
        "/api/v1/auth/refresh",
        headers={
            "Origin": "http://localhost:5173",
            "Cookie": f"{settings.refresh_cookie_name}={second_raw}",
        },
    )
    assert after.status_code == 401


def test_expired_refresh_token_returns_401(refresh_test_env):
    client, session_factory = refresh_test_env
    user = _create_user(session_factory, email="citizen4@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen4@example.invalid").status_code == 200

    with session_factory() as db:
        row = db.scalar(select(RefreshToken).where(RefreshToken.user_id == user.user_id))
        assert row is not None
        row.expires_at = utc_now() - timedelta(minutes=1)
        db.commit()

    res = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 401


def test_inactive_user_refresh_returns_401(refresh_test_env):
    client, session_factory = refresh_test_env
    user = _create_user(session_factory, email="citizen5@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen5@example.invalid").status_code == 200

    with session_factory() as db:
        db_user = db.get(User, user.user_id)
        assert db_user is not None
        db_user.is_active = False
        db.commit()

    res = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 401


def test_logout_revokes_refresh_token_and_clears_cookies(refresh_test_env):
    client, session_factory = refresh_test_env
    user = _create_user(session_factory, email="citizen6@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen6@example.invalid").status_code == 200
    raw_refresh = client.cookies.get(settings.refresh_cookie_name, path="/api/v1/auth")

    logout_res = client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 200

    with session_factory() as db:
        rows = db.scalars(select(RefreshToken).where(RefreshToken.user_id == user.user_id)).all()
        assert len(rows) == 1
        assert rows[0].revoked_at is not None

    # Replaying logged-out refresh token must fail
    client.cookies.clear()
    assert (
        client.post(
            "/api/v1/auth/refresh",
            headers={
                "Origin": "http://localhost:5173",
                "Cookie": f"{settings.refresh_cookie_name}={raw_refresh}",
            },
        ).status_code
        == 401
    )


def test_refresh_rejects_untrusted_and_missing_csrf_origin_and_referer(refresh_test_env):
    client, session_factory = refresh_test_env
    _create_user(session_factory, email="citizen7@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen7@example.invalid").status_code == 200

    missing_both = client.post("/api/v1/auth/refresh")
    assert missing_both.status_code == 403

    bad_origin = client.post("/api/v1/auth/refresh", headers={"Origin": "https://evil.example"})
    assert bad_origin.status_code == 403

    bad_referer = client.post(
        "/api/v1/auth/refresh",
        headers={"Referer": "https://evil.example/attack.html"},
    )
    assert bad_referer.status_code == 403


def test_missing_refresh_cookie_and_access_token_as_refresh_return_401(refresh_test_env):
    client, session_factory = refresh_test_env
    res = client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 401

    _create_user(session_factory, email="citizen8@example.invalid", role=UserRole.CITIZEN)
    login_res = _login(client, "citizen8@example.invalid")
    assert login_res.status_code == 200
    access_jwt = login_res.json()["access_token"]
    client.cookies.clear()
    bad_refresh = client.post(
        "/api/v1/auth/refresh",
        headers={
            "Origin": "http://localhost:5173",
            "Cookie": f"{settings.refresh_cookie_name}={access_jwt}",
        },
    )
    assert bad_refresh.status_code == 401


def test_concurrent_refresh_rotation_allows_at_most_one_winner(refresh_test_env):
    client, session_factory = refresh_test_env
    _create_user(session_factory, email="citizen9@example.invalid", role=UserRole.CITIZEN)
    assert _login(client, "citizen9@example.invalid").status_code == 200
    raw_refresh = client.cookies.get(settings.refresh_cookie_name, path="/api/v1/auth")
    assert raw_refresh

    def _attempt() -> int:
        with TestClient(app) as local_client:
            r = local_client.post(
                "/api/v1/auth/refresh",
                headers={
                    "Origin": "http://localhost:5173",
                    "Cookie": f"{settings.refresh_cookie_name}={raw_refresh}",
                },
            )
            return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_attempt)
        f2 = pool.submit(_attempt)
        statuses = sorted([f1.result(), f2.result()])

    assert statuses == [200, 401]


def test_migration_0019_upgrade_from_0018_and_downgrade_on_sqlite(tmp_path: Path):
    db_file = tmp_path / "mig_0019_check.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)

    command.upgrade(cfg, "0018_phase417_autonomous_routing")
    command.upgrade(cfg, "0019_phase418_refresh_tokens")

    engine = create_db_engine(db_url)
    try:
        inspector = inspect(engine)
        assert "refresh_tokens" in set(inspector.get_table_names())
        cols = {c["name"] for c in inspector.get_columns("refresh_tokens")}
        assert cols == {
            "token_id",
            "user_id",
            "token_hash",
            "expires_at",
            "revoked_at",
            "replaced_by_token_id",
            "created_at",
        }
        indexes = {idx["name"] for idx in inspector.get_indexes("refresh_tokens")}
        assert {"ix_refresh_tokens_user_id", "ix_refresh_tokens_expires_at"}.issubset(indexes)
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "0019_phase418_refresh_tokens"
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    command.check(cfg)
    command.downgrade(cfg, "0019_phase418_refresh_tokens")
    command.downgrade(cfg, "0018_phase417_autonomous_routing")
    engine = create_db_engine(db_url)
    try:
        assert "refresh_tokens" not in set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
