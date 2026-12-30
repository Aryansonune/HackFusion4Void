"""Focused Phase 2 tests for Smart Site Location validation, persistence, and authorization."""

from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.ai import AIConfig, AIProviderName, LLMGateway, MockLLMProvider, MockStep
from app.ai.intake_contracts import IntakeModelExtractionOutput
from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import User, UserRole
from app.models.intake_draft import IntakeUrgencyLevel
from app.services.intake_service import get_llm_gateway

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-phase2-smart-location-32b!"


@pytest.fixture()
def phase2_loc_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase2_loc.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)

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
    monkeypatch.setattr(settings, "ai_provider", "mock")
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


def _login(client: TestClient, sf, email: str) -> dict[str, str]:
    with sf() as db:
        db.add(
            User(
                email=email,
                full_name="Citizen Loc",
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


def test_gps_auto_persistence_and_reverse_geocode_optional(phase2_loc_env):
    client, sf = phase2_loc_env
    hdr1 = _login(client, sf, "cit-loc1@test.local")
    hdr2 = _login(client, sf, "cit-loc2@test.local")

    # 1. GPS_AUTO with reverse-geocoded address
    r1 = client.post(
        "/api/v1/grievances",
        headers={**hdr1, "Idempotency-Key": "p2-gps-1"},
        json={
            "category_id": "C001",
            "title": "Road damage near GPS site",
            "complaint_text": "Broken road surface verified at the site via GPS.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Shivajinagar",
            "location_source": "GPS_AUTO",
            "latitude": 19.1383,
            "longitude": 77.3210,
            "location_accuracy_m": 12.5,
            "location_address": "Station Road, Shivajinagar, Nanded",
            "reverse_geocoded_address": "Station Road, Nanded, Maharashtra",
            "confirm_submission": True,
        },
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["location_source"] == "GPS_AUTO"
    assert d1["latitude"] == 19.1383
    assert d1["longitude"] == 77.3210
    assert d1["location_accuracy_m"] == 12.5
    assert d1["reverse_geocoded_address"] == "Station Road, Nanded, Maharashtra"

    # Another citizen cannot access this grievance's location
    assert client.get(f"/api/v1/grievances/{d1['grievance_id']}", headers=hdr2).status_code == 404

    # 2. GPS_AUTO when reverse geocoding failed (reverse_geocoded_address=None) retains coordinates
    r2 = client.post(
        "/api/v1/grievances",
        headers={**hdr1, "Idempotency-Key": "p2-gps-2"},
        json={
            "category_id": "C001",
            "title": "Road damage without reverse geocode",
            "complaint_text": "Coordinates captured even when Nominatim reverse lookup fails.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Vazirabad",
            "location_source": "GPS_AUTO",
            "latitude": 19.15,
            "longitude": 77.31,
            "location_accuracy_m": 18.0,
            "location_address": "Near Old Bridge, Vazirabad",
            "reverse_geocoded_address": None,
            "confirm_submission": True,
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["location_source"] == "GPS_AUTO"
    assert r2.json()["latitude"] == 19.15
    assert r2.json()["reverse_geocoded_address"] is None


def test_manual_location_and_coordinate_consistency_validation(phase2_loc_env):
    client, sf = phase2_loc_env
    hdr = _login(client, sf, "cit-loc-val@test.local")

    # 1. Valid MANUAL submission (never fabricates coordinates)
    r_man = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": "p2-man-1"},
        json={
            "category_id": "C004",
            "title": "No water supply at lane 4",
            "complaint_text": "Reporting from office about home water supply issue.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Anand Nagar",
            "location_source": "MANUAL",
            "location_address": "Lane 4, Near Water Tank, Anand Nagar",
            "confirm_submission": True,
        },
    )
    assert r_man.status_code == 201, r_man.text
    assert r_man.json()["location_source"] == "MANUAL"
    assert r_man.json()["latitude"] is None
    assert r_man.json()["longitude"] is None

    # 2. Invalid latitude/longitude ranges -> 422
    r_bad_lat = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": "p2-bad-1"},
        json={
            "category_id": "C001",
            "title": "Invalid latitude test",
            "complaint_text": "Should reject out of range latitude.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Ward 1",
            "location_source": "GPS_AUTO",
            "latitude": 95.0,
            "longitude": 77.3,
            "confirm_submission": True,
        },
    )
    assert r_bad_lat.status_code == 422

    # 3. GPS_AUTO missing coordinates -> 422
    r_gps_nocoord = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": "p2-bad-2"},
        json={
            "category_id": "C001",
            "title": "GPS source without coords",
            "complaint_text": "Should reject GPS_AUTO when coordinates are missing.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Ward 1",
            "location_source": "GPS_AUTO",
            "confirm_submission": True,
        },
    )
    assert r_gps_nocoord.status_code == 422

    # 4. MANUAL with coordinates -> 422
    r_man_coords = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": "p2-bad-3"},
        json={
            "category_id": "C001",
            "title": "Manual with coords rejected",
            "complaint_text": "Manual source must not carry GPS coordinates.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Ward 1",
            "location_source": "MANUAL",
            "latitude": 19.1,
            "longitude": 77.3,
            "location_address": "Some street",
            "confirm_submission": True,
        },
    )
    assert r_man_coords.status_code == 422

    # 5. MANUAL missing location_address -> 422
    r_man_noaddr = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": "p2-bad-4"},
        json={
            "category_id": "C001",
            "title": "Manual missing address rejected",
            "complaint_text": "Manual source requires an address description.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Ward 1",
            "location_source": "MANUAL",
            "confirm_submission": True,
        },
    )
    assert r_man_noaddr.status_code == 422


def _create_ready_draft(client: TestClient, hdr: dict[str, str]) -> str:
    r_create = client.post(
        "/api/v1/intake/drafts",
        headers=hdr,
        json={
            "message_text": "Main water pipe burst near Shivajinagar crossroads.",
            "preferred_language": "en",
        },
    )
    assert r_create.status_code == 201, r_create.text
    draft_id = r_create.json()["draft_id"]

    r_patch = client.patch(
        f"/api/v1/intake/drafts/{draft_id}",
        headers=hdr,
        json={
            "candidate_category_id": "C004",
            "title": "Water pipe burst at crossroads",
            "complaint_text": "Main water pipe burst near Shivajinagar crossroads since morning.",
            "citizen_confirmed_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Shivajinagar",
            "status": "READY_FOR_REVIEW",
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    return draft_id


def test_intake_draft_confirm_location_forwarding_validation_and_idempotency(phase2_loc_env):
    client, sf = phase2_loc_env
    hdr = _login(client, sf, "cit-intake-loc@test.local")

    extraction = IntakeModelExtractionOutput(
        detected_language="en",
        language_confidence=0.95,
        candidate_category_id="C004",
        title="Water pipe burst at crossroads",
        description="Main water pipe burst near Shivajinagar crossroads since morning.",
        broad_location_taluka="Nanded",
        broad_location_locality="Shivajinagar",
        location_uncertainty_note=None,
        suggested_urgency=IntakeUrgencyLevel.HIGH,
        extraction_confidence=0.9,
        missing_details=[],
        clarification_questions=[],
        assistant_reply="Draft updated.",
    )
    llm_gw = LLMGateway(
        config=AIConfig(
            provider=AIProviderName.MOCK,
            default_model="gemini-3.5-flash-lite",
            approved_models=("gemini-3.5-flash-lite",),
            max_retries=1,
            retry_base_delay_seconds=0.0,
            retry_max_delay_seconds=0.0,
        ),
        provider=MockLLMProvider(
            scripted_steps=[MockStep(payload=extraction), MockStep(payload=extraction)]
        ),
        sleep_fn=lambda _: None,
    )
    app.dependency_overrides[get_llm_gateway] = lambda: llm_gw

    # 1. Invalid source/coordinate combinations rejected with 422 before submission
    draft_invalid = _create_ready_draft(client, hdr)
    assert (
        client.post(
            f"/api/v1/intake/drafts/{draft_invalid}/confirm",
            headers={**hdr, "Idempotency-Key": "p2-intake-bad-1"},
            json={"confirm_submission": True, "location_source": "GPS_AUTO"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/intake/drafts/{draft_invalid}/confirm",
            headers={**hdr, "Idempotency-Key": "p2-intake-bad-2"},
            json={
                "confirm_submission": True,
                "location_source": "MANUAL",
                "latitude": 19.1,
                "longitude": 77.3,
                "location_address": "Some lane",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/intake/drafts/{draft_invalid}/confirm",
            headers={**hdr, "Idempotency-Key": "p2-intake-bad-3"},
            json={"confirm_submission": True, "location_source": "MANUAL"},
        ).status_code
        == 422
    )

    # 2. GPS_AUTO location forwarded and persisted + idempotent replay + hash sensitivity
    gps_payload = {
        "confirm_submission": True,
        "location_source": "GPS_AUTO",
        "latitude": 19.1383,
        "longitude": 77.3210,
        "location_accuracy_m": 12.5,
        "location_address": "Station Road, Shivajinagar, Nanded",
        "reverse_geocoded_address": "Station Road, Nanded, Maharashtra",
    }
    r_gps = client.post(
        f"/api/v1/intake/drafts/{draft_invalid}/confirm",
        headers={**hdr, "Idempotency-Key": "p2-intake-gps-1"},
        json=gps_payload,
    )
    assert r_gps.status_code == 201, r_gps.text
    g_gps = r_gps.json()["grievance"]
    assert r_gps.json()["is_idempotent_replay"] is False
    assert g_gps["location_source"] == "GPS_AUTO"
    assert g_gps["latitude"] == 19.1383
    assert g_gps["longitude"] == 77.3210
    assert g_gps["location_accuracy_m"] == 12.5
    assert g_gps["location_address"] == "Station Road, Shivajinagar, Nanded"
    assert g_gps["reverse_geocoded_address"] == "Station Road, Nanded, Maharashtra"

    # Idempotent replay returns HTTP 200 with same grievance_id
    r_replay = client.post(
        f"/api/v1/intake/drafts/{draft_invalid}/confirm",
        headers={**hdr, "Idempotency-Key": "p2-intake-gps-1"},
        json=gps_payload,
    )
    assert r_replay.status_code == 200, r_replay.text
    assert r_replay.headers.get("X-Idempotent-Replay") == "true"
    assert r_replay.json()["is_idempotent_replay"] is True
    assert r_replay.json()["grievance"]["grievance_id"] == g_gps["grievance_id"]

    # Changing location fields with the same Idempotency-Key triggers 409 hash mismatch
    r_conflict = client.post(
        f"/api/v1/intake/drafts/{draft_invalid}/confirm",
        headers={**hdr, "Idempotency-Key": "p2-intake-gps-1"},
        json={**gps_payload, "latitude": 19.1400},
    )
    assert r_conflict.status_code == 409, r_conflict.text

    # 3. MANUAL location forwarded and persisted without fabricated coordinates
    draft_manual = _create_ready_draft(client, hdr)
    r_man = client.post(
        f"/api/v1/intake/drafts/{draft_manual}/confirm",
        headers={**hdr, "Idempotency-Key": "p2-intake-man-1"},
        json={
            "confirm_submission": True,
            "location_source": "MANUAL",
            "location_address": "Lane 4, Near Water Tank, Shivajinagar",
        },
    )
    assert r_man.status_code == 201, r_man.text
    g_man = r_man.json()["grievance"]
    assert g_man["location_source"] == "MANUAL"
    assert g_man["latitude"] is None
    assert g_man["longitude"] is None
    assert g_man["location_accuracy_m"] is None
    assert g_man["location_address"] == "Lane 4, Near Water Tank, Shivajinagar"
