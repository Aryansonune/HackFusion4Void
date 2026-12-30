"""Focused Phase 3 tests for secure citizen image upload validation, storage, and authorization."""

from collections.abc import Generator
import hashlib
from io import BytesIO
from pathlib import Path
import struct
import zlib

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import func, select

from app.api.deps import get_db
from app.config import settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import configure_argon2_concurrency, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import GrievanceEvidence, User, UserRole
from app.services import evidence_upload_service

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-phase3-img-upload-32b!"


def _make_valid_png(mode: str = "RGB", size: tuple[int, int] = (4, 4)) -> bytes:
    buf = BytesIO()
    color = (12, 34, 56, 128) if mode == "RGBA" else (12, 34, 56)
    Image.new(mode, size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_valid_jpeg(size: tuple[int, int] = (4, 4), exif_bytes: bytes | None = None) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", size, color=(200, 100, 50))
    if exif_bytes is not None:
        img.save(buf, format="JPEG", exif=exif_bytes)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def _make_valid_webp(mode: str = "RGB", size: tuple[int, int] = (4, 4)) -> bytes:
    buf = BytesIO()
    color = (10, 20, 30, 128) if mode == "RGBA" else (10, 20, 30)
    Image.new(mode, size, color=color).save(buf, format="WEBP")
    return buf.getvalue()


@pytest.fixture()
def phase3_img_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase3_img.db"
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
    evidence_dir = tmp_path / "evidence_store"
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(evidence_upload_service, "ROOT_DIR", tmp_path)
    orig_persist = evidence_upload_service.persist_citizen_evidence_uploads

    async def _persist_tmp(db, *, citizen, grievance_id, files, evidence_root=None):
        return await orig_persist(
            db,
            citizen=citizen,
            grievance_id=grievance_id,
            files=files,
            evidence_root=evidence_root or evidence_dir,
        )

    monkeypatch.setattr(
        "app.api.v1.intake.persist_citizen_evidence_uploads",
        _persist_tmp,
    )
    reset_rate_limiters()
    configure_argon2_concurrency(settings.argon2_max_concurrency)

    def _override_get_db() -> Generator:
        with sf2() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, sf2, evidence_dir
    finally:
        client.close()
        app.dependency_overrides.clear()
        reset_rate_limiters()
        configure_argon2_concurrency(settings.argon2_max_concurrency)
        engine2.dispose()


def _login_user(
    client: TestClient,
    sf,
    email: str,
    role: str = UserRole.CITIZEN.value,
    department_id: str | None = None,
) -> dict[str, str]:
    with sf() as db:
        db.add(
            User(
                email=email,
                full_name="Phase 3 User",
                password_hash=hash_password("StrongTestPassword!123"),
                role=role,
                department_id=department_id,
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
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create_grievance(client: TestClient, hdr: dict[str, str], key: str) -> str:
    r = client.post(
        "/api/v1/grievances",
        headers={**hdr, "Idempotency-Key": key},
        json={
            "category_id": "C001",
            "title": "Pothole image upload test",
            "complaint_text": "Large pothole at main intersection needs urgent repair.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Shivajinagar",
            "confirm_submission": True,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["grievance_id"]


def test_valid_jpeg_png_webp_uploads_sha256_and_dedup(phase3_img_env):
    client, sf, evidence_dir = phase3_img_env
    hdr = _login_user(client, sf, "cit-img1@test.local")
    gid = _create_grievance(client, hdr, "p3-img-1")

    jpg = _make_valid_jpeg()
    png = _make_valid_png()
    webp = _make_valid_webp()

    r = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr,
        files=[
            ("files", ("../../evil.exe", jpg, "image/jpeg")),
            ("files", ("photo.png", png, "image/png")),
            ("files", ("photo.webp", webp, "image/webp")),
        ],
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["uploaded_count"] == 3
    items = body["items"]
    assert items[0]["content_type"] == "image/jpeg"
    assert items[1]["content_type"] == "image/png"
    assert items[2]["content_type"] == "image/webp"
    for item in items:
        assert "storage_key" not in item
        assert "path" not in item

    # Verify server-controlled storage keys on disk (.jpg, .png, .webp) and exact sanitized hashes
    with sf() as db:
        rows = list(db.scalars(select(GrievanceEvidence).where(GrievanceEvidence.grievance_id == gid)).all())
        assert len(rows) == 3
        by_id = {row.evidence_id: row for row in rows}
        for item in items:
            row = by_id[item["evidence_id"]]
            assert row.storage_key.endswith((".jpg", ".png", ".webp"))
            stored_path = evidence_dir / row.storage_key
            assert stored_path.is_file()
            stored_bytes = stored_path.read_bytes()
            assert item["sha256"] == hashlib.sha256(stored_bytes).hexdigest()
            assert item["file_size_bytes"] == len(stored_bytes)
            assert row.sha256 == item["sha256"]
            assert row.size_bytes == item["file_size_bytes"]

    # Duplicate upload reuses existing record without creating duplicate DB row or file
    r_dup = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr,
        files=[("files", ("again.jpg", jpg, "image/jpeg"))],
    )
    assert r_dup.status_code == 201, r_dup.text
    assert r_dup.json()["items"][0]["evidence_id"] == items[0]["evidence_id"]
    with sf() as db:
        count = db.scalar(select(func.count(GrievanceEvidence.evidence_id)).where(GrievanceEvidence.grievance_id == gid))
        assert count == 3
    assert len(list(evidence_dir.iterdir())) == 3


def test_rejections_mismatch_malformed_oversized_empty_and_auth(phase3_img_env):
    client, sf, evidence_dir = phase3_img_env
    hdr1 = _login_user(client, sf, "cit-img2@test.local")
    hdr2 = _login_user(client, sf, "cit-img3@test.local")
    officer_hdr = _login_user(
        client, sf, "off-img@test.local", role=UserRole.OFFICER.value, department_id="D001"
    )
    gid = _create_grievance(client, hdr1, "p3-img-2")

    # Unauthenticated -> 401
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            files=[("files", ("a.png", _make_valid_png(), "image/png"))],
        ).status_code
        == 401
    )

    # Another citizen -> 404; Officer -> 403
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr2,
            files=[("files", ("a.png", _make_valid_png(), "image/png"))],
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=officer_hdr,
            files=[("files", ("a.png", _make_valid_png(), "image/png"))],
        ).status_code
        == 403
    )

    # Empty -> 422
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr1,
            files=[("files", ("empty.png", b"", "image/png"))],
        ).status_code
        == 422
    )

    # Oversized (> 5 MB) -> 413
    oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024 + 1))
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr1,
            files=[("files", ("big.png", oversized, "image/png"))],
        ).status_code
        == 413
    )

    # MIME / signature mismatch (PNG bytes declared as image/jpeg) -> 422
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr1,
            files=[("files", ("spoof.jpg", _make_valid_png(), "image/jpeg"))],
        ).status_code
        == 422
    )

    # SVG active content -> 422
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr1,
            files=[("files", ("xss.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml"))],
        ).status_code
        == 422
    )

    # Malformed image bytes with valid magic prefix -> 422
    for name, payload, ctype in (
        ("bad.jpg", b"\xff\xd8\xffcorrupted_jpeg_data", "image/jpeg"),
        ("bad.png", b"\x89PNG\r\n\x1a\ncorrupted_png_data", "image/png"),
        ("bad.webp", b"RIFF\x10\x00\x00\x00WEBPbadchunk", "image/webp"),
    ):
        assert (
            client.post(
                f"/api/v1/intake/grievances/{gid}/evidence",
                headers=hdr1,
                files=[("files", (name, payload, ctype))],
            ).status_code
            == 422
        )

    # Partial batch failure: valid file #1 + malformed file #2 -> 422 and zero orphaned files on disk
    r_partial = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr1,
        files=[
            ("files", ("good.png", _make_valid_png(), "image/png")),
            ("files", ("bad.jpg", b"\xff\xd8\xffcorrupted", "image/jpeg")),
        ],
    )
    assert r_partial.status_code == 422
    assert not evidence_dir.exists() or len(list(evidence_dir.iterdir())) == 0


def test_security_hardening_limits_truncation_bombs_and_rollback(
    phase3_img_env, monkeypatch: pytest.MonkeyPatch
):
    client, sf, evidence_dir = phase3_img_env
    hdr = _login_user(client, sf, "cit-sec@test.local")
    gid = _create_grievance(client, hdr, "p3-sec-1")

    def _png_chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    # 1. Corrupt/truncated zlib IDAT stream with valid PNG chunk CRCs -> 422
    ihdr_1x1 = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    corrupt_png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr_1x1)
        + _png_chunk(b"IDAT", b"not-a-zlib-stream")
        + _png_chunk(b"IEND", b"")
    )
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr,
            files=[("files", ("corrupt_idat.png", corrupt_png, "image/png"))],
        ).status_code
        == 422
    )

    # 2. Truncated JPEG missing EOI (\xff\xd9) -> 422
    truncated_jpg = _make_valid_jpeg()[:-2]
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr,
            files=[("files", ("trunc.jpg", truncated_jpg, "image/jpeg"))],
        ).status_code
        == 422
    )

    # 3. Excessive image dimensions / decompression bomb (10000x10000 > 8192 / 25MP) -> 422
    ihdr_bomb = struct.pack(">IIBBBBB", 10000, 10000, 8, 2, 0, 0, 0)
    bomb_png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr_bomb)
        + _png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + _png_chunk(b"IEND", b"")
    )
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr,
            files=[("files", ("bomb.png", bomb_png, "image/png"))],
        ).status_code
        == 422
    )

    # 4. File count > MAX_INTAKE_IMAGES (6 files) -> 422
    png = _make_valid_png()
    assert (
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr,
            files=[("files", (f"img{i}.png", png, "image/png")) for i in range(6)],
        ).status_code
        == 422
    )

    # 5. Atomic DB rollback cleans up written files on commit failure
    from sqlalchemy.orm import Session

    def _boom_commit(self):
        raise RuntimeError("simulated db commit failure")

    monkeypatch.setattr(Session, "commit", _boom_commit)
    with pytest.raises(RuntimeError, match="simulated db commit failure"):
        client.post(
            f"/api/v1/intake/grievances/{gid}/evidence",
            headers=hdr,
            files=[("files", ("rollback.png", png, "image/png"))],
        )
    assert not evidence_dir.exists() or len(list(evidence_dir.iterdir())) == 0


def test_pillow_exif_stripping_transparency_and_sanitized_dedup(phase3_img_env):
    client, sf, evidence_dir = phase3_img_env
    hdr = _login_user(client, sf, "cit-priv@test.local")
    gid = _create_grievance(client, hdr, "p3-priv-1")

    # 1. JPEG with synthetic EXIF GPS + Camera Make metadata -> stripped on disk
    exif = Image.Exif()
    exif[271] = "TestCameraMaker"  # Make
    exif[34853] = {1: "N", 2: (19.0, 0.0, 0.0)}  # GPSInfo
    jpg_with_exif = _make_valid_jpeg(size=(8, 6), exif_bytes=exif.tobytes())
    assert b"TestCameraMaker" in jpg_with_exif

    r1 = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr,
        files=[("files", ("camera.jpg", jpg_with_exif, "image/jpeg"))],
    )
    assert r1.status_code == 201, r1.text
    item1 = r1.json()["items"][0]

    with sf() as db:
        row1 = db.scalar(
            select(GrievanceEvidence).where(GrievanceEvidence.evidence_id == item1["evidence_id"])
        )
        assert row1 is not None
        stored_jpg = (evidence_dir / row1.storage_key).read_bytes()
    assert b"TestCameraMaker" not in stored_jpg
    with Image.open(BytesIO(stored_jpg)) as opened:
        assert opened.format == "JPEG"
        assert opened.size == (8, 6)
        assert len(opened.getexif()) == 0
    assert item1["sha256"] == hashlib.sha256(stored_jpg).hexdigest()

    # 2. Same image uploaded without EXIF deduplicates to the exact same sanitized hash/evidence_id
    jpg_plain = _make_valid_jpeg(size=(8, 6))
    r2 = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr,
        files=[("files", ("plain.jpg", jpg_plain, "image/jpeg"))],
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["items"][0]["evidence_id"] == item1["evidence_id"]

    # 3. Transparent RGBA PNG and RGBA WebP preserve alpha channel after sanitization
    rgba_png = _make_valid_png(mode="RGBA", size=(6, 6))
    rgba_webp = _make_valid_webp(mode="RGBA", size=(6, 6))
    r3 = client.post(
        f"/api/v1/intake/grievances/{gid}/evidence",
        headers=hdr,
        files=[
            ("files", ("alpha.png", rgba_png, "image/png")),
            ("files", ("alpha.webp", rgba_webp, "image/webp")),
        ],
    )
    assert r3.status_code == 201, r3.text
    alpha_items = r3.json()["items"]
    with sf() as db:
        for it in alpha_items:
            row = db.scalar(
                select(GrievanceEvidence).where(GrievanceEvidence.evidence_id == it["evidence_id"])
            )
            assert row is not None
            raw_stored = (evidence_dir / row.storage_key).read_bytes()
            with Image.open(BytesIO(raw_stored)) as im:
                assert im.mode == "RGBA"
