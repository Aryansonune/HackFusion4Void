"""Tests for citizen multi-image upload, multimodal hints, provenance risk assessment, and evidence persistence."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin
import pytest

from app.api.deps import get_db
from app.config import ROOT_DIR, settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.main import app
from app.models import DepartmentDirectory, Grievance, GrievanceCategoryMaster, GrievanceEvidence, User, UserRole

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_JWT_SECRET = "test-only-phase419-intake-images-jwt-secret-32b!"

def _make_jpeg_with_exif() -> bytes:
    buf = BytesIO()
    exif = Image.Exif()
    exif[271] = "TestCam"
    exif[272] = "Cam-1"
    exif[36867] = "2026:12:30 01:00:00"
    img = Image.new("RGB", (32, 32))
    px = img.load()
    for y in range(32):
        for x in range(32):
            px[x, y] = ((x * 37 + y * 17) % 256, (x * 13 + y * 53) % 256, (x * 29 + y * 41) % 256)
    img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


def _make_png_clean() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color=(80, 120, 160)).save(buf, format="PNG")
    return buf.getvalue()


def _make_png_ai_marker() -> bytes:
    buf = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("Software", "ComfyUI")
    Image.new("RGB", (16, 16), color=(100, 100, 100)).save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


JPEG_WITH_EXIF = _make_jpeg_with_exif()
PNG_CLEAN = _make_png_clean()
PNG_AI_MARKER = _make_png_ai_marker()


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def image_intake_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase419_images.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        db.add(
            DepartmentDirectory(
                department_id="D001",
                department_name="Public Works Department",
                service_scope="Roads",
                jurisdiction_type="Urban/Rural",
                jurisdiction_mapping="District-wide",
                contact_email_demo="pwd.demo@example.invalid",
                contact_channel="Portal",
                mock_webhook_id="WH-001",
                is_real_contact=False,
                notes="Test",
            )
        )
        db.flush()
        db.add(
            GrievanceCategoryMaster(
                category_id="C001",
                category="Road",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="Public Works Department",
                default_assignee="PWD Duty Officer",
                sla_days=7,
                sensitive=False,
                identity_hiding=False,
                default_priority="P2",
                auto_resolution_allowed=False,
                policy_note="Road safety",
            )
        )
        db.commit()

    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "ai_provider", "mock")
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    created_grievance_ids: list[str] = []
    try:
        yield client, session_factory, created_grievance_ids
    finally:
        for gid in created_grievance_ids:
            ev_dir = ROOT_DIR / "data" / "evidence" / gid
            if ev_dir.exists():
                for child in ev_dir.iterdir():
                    child.unlink(missing_ok=True)
                ev_dir.rmdir()
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine.dispose()


def _create_and_login(client: TestClient, session_factory, *, email: str, role: UserRole, dept: str | None = None) -> User:
    with session_factory() as db:
        user = User(
            email=email,
            full_name=f"User {role.value}",
            password_hash=hash_password("StrongPass!123"),
            role=role.value,
            department_id=dept,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    res = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass!123"})
    assert res.status_code == 200
    return user


def test_analyze_multiple_images_and_safe_provenance_handling(image_intake_env):
    client, session_factory, _ = image_intake_env
    _create_and_login(client, session_factory, email="cit1@example.invalid", role=UserRole.CITIZEN)

    res = client.post(
        "/api/v1/intake/images/analyze",
        data={"description": "Large pothole near school gate"},
        files=[
            ("files", ("pothole_photo.jpg", JPEG_WITH_EXIF, "image/jpeg")),
            ("files", ("whatsapp_crop.png", PNG_CLEAN, "image/png")),
            ("files", ("ai_sample.png", PNG_AI_MARKER, "image/png")),
        ],
    )
    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 3
    assert body["items"][0]["authenticity_status"] == "LIKELY_AUTHENTIC"
    assert body["items"][0]["provenance_risk"] == "LOW"
    assert body["items"][0]["suggested_category_hint"] == "Road"
    assert body["items"][1]["authenticity_status"] == "INCONCLUSIVE"
    assert body["items"][1]["provenance_risk"] == "MEDIUM"
    assert body["items"][2]["authenticity_status"] == "SUSPECTED_AI_GENERATED"
    assert body["items"][2]["provenance_risk"] == "HIGH"
    assert body["overall_provenance_risk"] == "HIGH"
    assert "ever rejected automatically" in body["advisory_note"].lower()


def test_invalid_image_and_role_restrictions(image_intake_env):
    client, session_factory, _ = image_intake_env
    _create_and_login(client, session_factory, email="cit2@example.invalid", role=UserRole.CITIZEN)

    bad = client.post(
        "/api/v1/intake/images/analyze",
        files=[("files", ("not_an_image.jpg", b"not-real-image-bytes", "image/jpeg"))],
    )
    assert bad.status_code == 422

    too_many = client.post(
        "/api/v1/intake/images/analyze",
        files=[("files", (f"img{i}.png", PNG_CLEAN, "image/png")) for i in range(6)],
    )
    assert too_many.status_code == 422

    client.cookies.clear()
    _create_and_login(client, session_factory, email="off1@example.invalid", role=UserRole.OFFICER, dept="D001")
    forbidden = client.post(
        "/api/v1/intake/images/analyze",
        files=[("files", ("pothole.png", PNG_CLEAN, "image/png"))],
    )
    assert forbidden.status_code == 403


def test_citizen_uploads_multiple_evidence_images_to_owned_grievance(image_intake_env):
    client, session_factory, created_ids = image_intake_env
    cit = _create_and_login(client, session_factory, email="cit3@example.invalid", role=UserRole.CITIZEN)

    with session_factory() as db:
        g = Grievance(
            citizen_user_id=cit.user_id,
            category_id="C001",
            department_id="D001",
            policy_category="Road",
            policy_subcategory="Potholes",
            policy_department_id="D001",
            policy_department_name="Public Works Department",
            policy_sla_days=7,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="HIGH",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Road safety",
            title="Deep pothole near school",
            complaint_text="Deep pothole causing traffic hazard near school gate.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Anand Nagar",
            status="UNDER_HUMAN_REVIEW",
            priority="HIGH",
            sla_due_at=datetime.now(timezone.utc) + timedelta(days=7),
            idempotency_key="phase419-test-idem-key",
            idempotency_request_hash="a" * 64,
        )
        db.add(g)
        db.commit()
        gid = g.grievance_id
        created_ids.append(gid)

    upload_res = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        files=[
            ("files", ("road1.jpg", JPEG_WITH_EXIF, "image/jpeg")),
            ("files", ("road2.png", PNG_CLEAN, "image/png")),
        ],
    )
    assert upload_res.status_code == 201
    payload = upload_res.json()
    assert payload["uploaded_count"] == 2
    assert len(payload["items"]) == 2

    with session_factory() as db:
        rows = db.query(GrievanceEvidence).filter(GrievanceEvidence.grievance_id == gid).all()
        assert len(rows) == 2
