"""Focused tests for Phase 2 reverse-geocoding backend proxy, cache, and rate limit."""

from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pytest

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.main import app
from app.models import User, UserRole
from app.services import reverse_geocode_service as rg_service

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-phase2-reverse-geo-32b!"


@pytest.fixture()
def reverse_geo_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase2_rg.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(
        settings,
        "reverse_geocode_user_agent",
        "HackFusionTest/1.0 (contact: qa@hackfusion.local)",
    )
    monkeypatch.setattr(
        settings,
        "reverse_geocode_provider_url",
        "https://nominatim.openstreetmap.org/reverse",
    )
    reset_rate_limiters()
    rg_service.reset_reverse_geocode_state()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with sf() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, sf, monkeypatch
    finally:
        client.close()
        app.dependency_overrides.clear()
        rg_service.reset_reverse_geocode_state()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine.dispose()


def _login_citizen(client: TestClient, sf, email: str) -> dict[str, str]:
    with sf() as db:
        db.add(
            User(
                email=email,
                full_name="Citizen RG",
                password_hash=hash_password("StrongTestPassword!123"),
                role=UserRole.CITIZEN.value,
                is_active=True,
                token_version=1,
            )
        )
        db.commit()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongTestPassword!123"},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _mock_httpx_response(status_code: int, payload: object, headers: dict[str, str] | None = None) -> httpx.Response:
    req = httpx.Request("GET", "https://nominatim.openstreetmap.org/reverse")
    if isinstance(payload, (dict, list)):
        return httpx.Response(status_code, json=payload, headers=headers, request=req)
    return httpx.Response(status_code, content=str(payload).encode("utf-8"), headers=headers, request=req)


def test_reverse_geocode_auth_validation_user_agent_and_cache(reverse_geo_env):
    client, sf, monkeypatch = reverse_geo_env

    # Unauthenticated rejected
    assert client.get("/api/v1/location/reverse?lat=19.1383&lon=77.3210").status_code == 401

    hdr = _login_citizen(client, sf, "cit-rg@test.local")

    # Invalid coordinates rejected
    assert client.get("/api/v1/location/reverse?lat=95&lon=77.3", headers=hdr).status_code == 422
    assert client.get("/api/v1/location/reverse?lat=19.1&lon=200", headers=hdr).status_code == 422

    calls: list[dict] = []

    def fake_get(url, *, params=None, headers=None, timeout=None):
        calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        return _mock_httpx_response(
            200,
            {
                "display_name": "Station Road, Shivajinagar, Nanded",
                "name": "Bus Stand",
                "address": {
                    "road": "Station Road",
                    "suburb": "Shivajinagar",
                    "subdistrict": "Nanded",
                    "state": "Maharashtra",
                    "postcode": "431602",
                    "country": "India",
                },
            },
        )

    monkeypatch.setattr(rg_service.httpx, "get", fake_get)

    # First lookup -> cache miss
    r1 = client.get("/api/v1/location/reverse?lat=19.138301&lon=77.321001", headers=hdr)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["cached"] is False
    assert d1["display_name"] == "Station Road, Shivajinagar, Nanded"
    assert d1["street"] == "Station Road"
    assert d1["locality"] == "Shivajinagar"
    assert d1["taluka"] == "Nanded"
    assert d1["attribution"] == "© OpenStreetMap contributors"
    assert "user_agent" not in d1
    assert "provider_url" not in d1
    assert len(calls) == 1
    assert calls[0]["headers"]["User-Agent"] == "HackFusionTest/1.0 (contact: qa@hackfusion.local)"
    assert set(calls[0]["params"].keys()) == {"format", "addressdetails", "zoom", "lat", "lon"}

    # Equivalent rounded coordinates -> cache hit (no upstream call)
    r2 = client.get("/api/v1/location/reverse?lat=19.138304&lon=77.321004", headers=hdr)
    assert r2.status_code == 200, r2.text
    assert r2.json()["cached"] is True
    assert len(calls) == 1


def test_reverse_geocode_rate_limit_and_provider_errors(reverse_geo_env):
    client, sf, monkeypatch = reverse_geo_env
    hdr = _login_citizen(client, sf, "cit-rg-err@test.local")

    # 1. Timeout -> 504
    def raise_timeout(*_a, **_kw):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(rg_service.httpx, "get", raise_timeout)
    r_to = client.get("/api/v1/location/reverse?lat=19.11&lon=77.11", headers=hdr)
    assert r_to.status_code == 504

    # 2. Second distinct coordinate immediately within 1s window -> 429 rate limited
    r_rl = client.get("/api/v1/location/reverse?lat=19.22&lon=77.22", headers=hdr)
    assert r_rl.status_code == 429
    assert "Retry-After" in r_rl.headers

    # 3. Reset limiter and test malformed payload -> 502
    rg_service.reset_reverse_geocode_state()
    monkeypatch.setattr(
        rg_service.httpx,
        "get",
        lambda *_a, **_kw: _mock_httpx_response(200, {"unexpected": "shape"}),
    )
    assert client.get("/api/v1/location/reverse?lat=19.33&lon=77.33", headers=hdr).status_code == 502

    # 4. Reset limiter and test upstream 429 -> 503
    rg_service.reset_reverse_geocode_state()
    monkeypatch.setattr(
        rg_service.httpx,
        "get",
        lambda *_a, **_kw: _mock_httpx_response(429, {"error": "slow down"}, headers={"Retry-After": "2"}),
    )
    r_up429 = client.get("/api/v1/location/reverse?lat=19.44&lon=77.44", headers=hdr)
    assert r_up429.status_code == 503
    assert r_up429.headers.get("Retry-After") == "2"
