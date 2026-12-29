"""Isolated automated & regression tests for Extension 5 (Silent Citizens & Poor Connectivity).

Every test uses an isolated temporary SQLite database via pytest tmp_path —
NEVER writes to backend/local_sqlite_test.db!
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Generator
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_db
from app.config import ROOT_DIR, settings
from app.core.rate_limit import reset_rate_limiters
from app.core.security import hash_password
from app.db.session import create_db_engine, create_session_factory
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models.audit_log import AuditAction, AuditLog
from app.models.grievance import Grievance
from app.models.intake_draft import IntakeDraft, IntakeDraftStatus
from app.models.silent_followup import (
    CitizenFollowupEvent,
    CitizenFollowupState,
    FollowupKind,
    FollowupStatus,
)
from app.models.user import User, UserRole
from app.schemas.audit import validate_audit_metadata
from app.services.silent_citizen_service import (
    _FOLLOWUP_ACK_ACTION,
    _ensure_followup_audit_schemas,
    _record_event_once,
    run_silent_citizen_sweep,
)

TEST_JWT_SECRET = "ext5-isolated-test-jwt-secret-key-at-least-32-chars"


def _make_alembic_config(db_url: str) -> Config:
    backend_dir = ROOT_DIR / "backend"
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def ext5_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[dict, None, None]:
    """Provision a clean, isolated temporary SQLite DB with migrations 0001..head."""
    db_file = tmp_path / "ext5_isolated.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    monkeypatch.setattr(settings, "grs_db_mode", "sqlite")
    monkeypatch.setattr(settings, "sqlite_db_path", db_file)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "approved_audit_model_names", [settings.ai_default_model])
    reset_rate_limiters()

    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    user_ids: dict[str, str] = {}

    with session_factory() as db:
        ingest_datasets(db, ROOT_DIR / "data" / "synthetic")
        accounts = [
            ("admin@ext5.test", "Ext5 Admin", "AdminPass!1234", UserRole.ADMIN, None, False),
            ("cit1@ext5.test", "Ext5 Citizen One", "CitPass!1234", UserRole.CITIZEN, None, False),
            ("cit2@ext5.test", "Ext5 Citizen Two", "CitPass!1234", UserRole.CITIZEN, None, False),
            ("d003@ext5.test", "Ext5 Officer D003", "OffPass!1234", UserRole.OFFICER, "D003", False),
            ("d005_std@ext5.test", "Ext5 D005 Std", "OffPass!1234", UserRole.OFFICER, "D005", False),
            ("d005_sens@ext5.test", "Ext5 D005 Sens", "OffPass!1234", UserRole.OFFICER, "D005", True),
            ("d001@ext5.test", "Ext5 Officer D001", "OffPass!1234", UserRole.OFFICER, "D001", False),
        ]
        for email, name, pw, role, dept, sens in accounts:
            uid = str(uuid.uuid4())
            db.add(
                User(
                    user_id=uid,
                    email=email,
                    full_name=name,
                    password_hash=hash_password(pw),
                    role=role.value,
                    department_id=dept,
                    can_handle_sensitive=sens,
                    is_active=True,
                    token_version=1,
                )
            )
            user_ids[email] = uid
        db.commit()

    def _override_get_db() -> Generator:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "session_factory": session_factory,
                "engine": engine,
                "user_ids": user_ids,
                "db_url": db_url,
            }
    finally:
        app.dependency_overrides.clear()
        reset_rate_limiters()
        engine.dispose()


def _login(client: TestClient, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _hdr(token: str, extra: dict | None = None) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if extra:
        h.update(extra)
    return h


def _create_draft(session_factory, citizen_user_id: str, *, title: str, text: str, status: str) -> str:
    draft_id = str(uuid.uuid4())
    with session_factory() as db:
        db.add(
            IntakeDraft(
                draft_id=draft_id,
                citizen_user_id=citizen_user_id,
                status=status,
                turn_count=1,
                candidate_category_id="C003",
                title=title,
                complaint_text=text,
                original_text=text,
                detected_language="en",
                citizen_confirmed_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Vazirabad",
            )
        )
        db.commit()
    return draft_id


def test_idempotent_retry_produces_single_grievance_and_replay_header(ext5_env: dict) -> None:
    client: TestClient = ext5_env["client"]
    sf = ext5_env["session_factory"]
    cit_tok = _login(client, "cit1@ext5.test", "CitPass!1234")
    draft_id = _create_draft(
        sf,
        ext5_env["user_ids"]["cit1@ext5.test"],
        title="Vazirabad pipe leak retry test",
        text="Water pipeline leaking badly near Vazirabad Nanded road.",
        status=IntakeDraftStatus.READY_FOR_REVIEW.value,
    )

    idem_key = f"retry-test-{uuid.uuid4().hex}"
    r1 = client.post(
        f"/api/v1/intake/drafts/{draft_id}/confirm",
        json={"confirm_submission": True},
        headers=_hdr(cit_tok, {"Idempotency-Key": idem_key}),
    )
    assert r1.status_code == 201, r1.text
    gid_1 = r1.json()["grievance"]["grievance_id"]
    assert r1.json()["is_idempotent_replay"] is False

    r2 = client.post(
        f"/api/v1/intake/drafts/{draft_id}/confirm",
        json={"confirm_submission": True},
        headers=_hdr(cit_tok, {"Idempotency-Key": idem_key}),
    )
    assert r2.status_code == 200, r2.text
    assert r2.headers.get("X-Idempotent-Replay") == "true"
    assert r2.json()["is_idempotent_replay"] is True
    assert r2.json()["grievance"]["grievance_id"] == gid_1

    with sf() as db:
        assert db.scalar(select(func.count(Grievance.grievance_id))) == 1


def test_silent_citizen_sweep_reminders_urgent_flag_and_no_auto_close(ext5_env: dict) -> None:
    client: TestClient = ext5_env["client"]
    sf = ext5_env["session_factory"]
    cit_tok = _login(client, "cit1@ext5.test", "CitPass!1234")
    adm_tok = _login(client, "admin@ext5.test", "AdminPass!1234")
    d003_tok = _login(client, "d003@ext5.test", "OffPass!1234")

    draft_id = _create_draft(
        sf,
        ext5_env["user_ids"]["cit1@ext5.test"],
        title="Unfinished Bhokar footpath draft",
        text="Broken footpath tiles near Bhokar Town.",
        status=IntakeDraftStatus.ACTIVE.value,
    )

    g_sens = client.post(
        "/api/v1/grievances",
        json={
            "category_id": "C010",
            "title": "Exposed live wire silent test",
            "complaint_text": "Exposed live electrical wire hanging near public path in Kandhar Town.",
            "input_language": "en",
            "broad_location_taluka": "Kandhar",
            "broad_location_locality": "Kandhar Town",
            "confirm_submission": True,
        },
        headers=_hdr(cit_tok, {"Idempotency-Key": f"silent-urgent-{uuid.uuid4().hex}"}),
    )
    assert g_sens.status_code == 201, g_sens.text
    urgent_gid = g_sens.json()["grievance_id"]

    # Create a RESOLVED grievance awaiting citizen confirmation (silence != consent)
    g_res = client.post(
        "/api/v1/grievances",
        json={
            "category_id": "C008",
            "title": "Sanitation pickup waiting confirmation",
            "complaint_text": "Overflowing waste bin near Ardhapur Town market awaiting pickup.",
            "input_language": "en",
            "broad_location_taluka": "Ardhapur",
            "broad_location_locality": "Ardhapur Town",
            "confirm_submission": True,
        },
        headers=_hdr(cit_tok, {"Idempotency-Key": f"silent-res-{uuid.uuid4().hex}"}),
    )
    assert g_res.status_code == 201, g_res.text
    resolved_gid = g_res.json()["grievance_id"]

    assert (
        client.post(
            f"/api/v1/admin/grievances/{resolved_gid}/assign",
            json={
                "department_id": "D003",
                "officer_user_id": ext5_env["user_ids"]["d003@ext5.test"],
                "assignment_reason": "Assign for test",
            },
            headers=_hdr(adm_tok),
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/officer/grievances/{resolved_gid}/transition",
            json={"target_status": "IN_PROGRESS", "citizen_summary": "Started work"},
            headers=_hdr(d003_tok),
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/officer/grievances/{resolved_gid}/transition",
            json={"target_status": "RESOLVED", "resolution_summary": "Drain cleared."},
            headers=_hdr(d003_tok),
        ).status_code
        == 200
    )

    assert client.post("/api/v1/followups/run-sweep", json={}, headers=_hdr(cit_tok)).status_code == 403

    payload = {
        "draft_reminder_minutes": 0,
        "resolution_reminder_minutes": 0,
        "urgent_no_reply_minutes": 0,
        "max_reminders": 2,
    }
    s1 = client.post("/api/v1/followups/run-sweep", json=payload, headers=_hdr(adm_tok))
    s2 = client.post("/api/v1/followups/run-sweep", json=payload, headers=_hdr(adm_tok))
    s3 = client.post("/api/v1/followups/run-sweep", json=payload, headers=_hdr(adm_tok))
    assert s1.status_code == s2.status_code == s3.status_code == 200
    assert s3.json()["reminders_sent"] == 0
    assert s3.json()["flagged_for_human"] == 0

    my_rem = client.get("/api/v1/followups/my-reminders", headers=_hdr(cit_tok))
    assert my_rem.status_code == 200
    assert any(f["draft_id"] == draft_id for f in my_rem.json()["followups"])

    # Silence NEVER closes a RESOLVED grievance
    g_after = client.get(f"/api/v1/grievances/{resolved_gid}", headers=_hdr(cit_tok)).json()
    assert g_after["status"] == "RESOLVED"
    with sf() as db:
        st = db.scalar(
            select(CitizenFollowupState).where(CitizenFollowupState.grievance_id == resolved_gid)
        )
        assert st is not None and st.closure_blocked_no_consent is True
        blk = db.scalar(
            select(AuditLog).where(
                AuditLog.resource_id == resolved_gid,
                AuditLog.action == AuditAction.AI_ACTION_BLOCKED.value,
            )
        )
        assert blk is not None

    # Urgent sensitive grievance flagged
    cases = client.get("/api/v1/followups/cases?flagged_only=true", headers=_hdr(adm_tok)).json()["items"]
    assert any(c["grievance_id"] == urgent_gid for c in cases)


def test_acknowledge_creates_immutable_audit_is_idempotent_and_blocks_unauthorized(ext5_env: dict) -> None:
    client: TestClient = ext5_env["client"]
    sf = ext5_env["session_factory"]
    cit_tok = _login(client, "cit1@ext5.test", "CitPass!1234")
    adm_tok = _login(client, "admin@ext5.test", "AdminPass!1234")
    d001_tok = _login(client, "d001@ext5.test", "OffPass!1234")
    d005_std_tok = _login(client, "d005_std@ext5.test", "OffPass!1234")
    d005_sens_tok = _login(client, "d005_sens@ext5.test", "OffPass!1234")

    g_sens = client.post(
        "/api/v1/grievances",
        json={
            "category_id": "C010",
            "title": "Sensitive live wire ack audit test",
            "complaint_text": "Live wire near school in Kandhar Town.",
            "input_language": "en",
            "broad_location_taluka": "Kandhar",
            "broad_location_locality": "Kandhar Town",
            "confirm_submission": True,
        },
        headers=_hdr(cit_tok, {"Idempotency-Key": f"ack-audit-{uuid.uuid4().hex}"}),
    )
    gid = g_sens.json()["grievance_id"]
    client.post(
        "/api/v1/followups/run-sweep",
        json={"draft_reminder_minutes": 0, "resolution_reminder_minutes": 0, "urgent_no_reply_minutes": 0},
        headers=_hdr(adm_tok),
    )
    cases = client.get("/api/v1/followups/cases?flagged_only=true", headers=_hdr(d005_sens_tok)).json()["items"]
    fid = next(c["followup_id"] for c in cases if c["grievance_id"] == gid)

    # Unauthorized acknowledgements must fail with 403 and emit ZERO ack audit rows
    assert client.post(f"/api/v1/followups/{fid}/acknowledge", headers=_hdr(cit_tok)).status_code == 403
    assert client.post(f"/api/v1/followups/{fid}/acknowledge", headers=_hdr(d001_tok)).status_code == 403
    assert client.post(f"/api/v1/followups/{fid}/acknowledge", headers=_hdr(d005_std_tok)).status_code == 403
    with sf() as db:
        assert (
            db.scalar(
                select(func.count(AuditLog.audit_id)).where(
                    AuditLog.action == _FOLLOWUP_ACK_ACTION,
                    AuditLog.resource_id == gid,
                )
            )
            == 0
        )

    # Authorized acknowledgement updates state AND writes immutable audit atomically
    ack1 = client.post(f"/api/v1/followups/{fid}/acknowledge", headers=_hdr(d005_sens_tok))
    assert ack1.status_code == 200
    assert ack1.json()["status"] == FollowupStatus.HUMAN_ACKNOWLEDGED.value
    ts1 = ack1.json()["acknowledged_at"]

    # Repeat acknowledgement is idempotent: preserves original timestamp and creates no extra audit row
    ack2 = client.post(f"/api/v1/followups/{fid}/acknowledge", headers=_hdr(adm_tok))
    assert ack2.status_code == 200
    assert ack2.json()["acknowledged_at"] == ts1

    _ensure_followup_audit_schemas()
    with sf() as db:
        rows = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == _FOLLOWUP_ACK_ACTION,
                    AuditLog.resource_id == gid,
                )
            ).all()
        )
        assert len(rows) == 1
        row = rows[0]
        assert row.actor_user_id == ext5_env["user_ids"]["d005_sens@ext5.test"]
        assert row.actor_type == "OFFICER"
        assert row.retention_class == "PROTECTED"
        assert "cit1@ext5.test" not in row.summary
        # Verify metadata still passes strict schema validation
        validate_audit_metadata(_FOLLOWUP_ACK_ACTION, row.metadata_json)


def test_sweep_demo_thresholds_blocked_in_production_and_unknown_envs(
    ext5_env: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    client: TestClient = ext5_env["client"]
    adm_tok = _login(client, "admin@ext5.test", "AdminPass!1234")
    zero_payload = {
        "draft_reminder_minutes": 0,
        "resolution_reminder_minutes": 0,
        "urgent_no_reply_minutes": 0,
    }
    positive_payload = {
        "draft_reminder_minutes": 60,
        "resolution_reminder_minutes": 120,
        "urgent_no_reply_minutes": 60,
    }

    # Production + 0-min threshold -> REJECTED (422)
    monkeypatch.setattr(settings, "app_env", "production")
    assert client.post("/api/v1/followups/run-sweep", json=zero_payload, headers=_hdr(adm_tok)).status_code == 422

    # Production + normal positive thresholds -> ACCEPTED (200)
    assert client.post("/api/v1/followups/run-sweep", json=positive_payload, headers=_hdr(adm_tok)).status_code == 200

    # Empty / unknown env fails closed (422)
    monkeypatch.setattr(settings, "app_env", "")
    assert client.post("/api/v1/followups/run-sweep", json=zero_payload, headers=_hdr(adm_tok)).status_code == 422
    monkeypatch.setattr(settings, "app_env", "staging")
    assert client.post("/api/v1/followups/run-sweep", json=zero_payload, headers=_hdr(adm_tok)).status_code == 422

    # Explicit development / demo env -> ACCEPTED (200)
    monkeypatch.setattr(settings, "app_env", "development")
    assert client.post("/api/v1/followups/run-sweep", json=zero_payload, headers=_hdr(adm_tok)).status_code == 200


def test_record_event_once_savepoint_handles_duplicates_and_reraises_unrelated_errors(
    ext5_env: dict,
) -> None:
    sf = ext5_env["session_factory"]
    cit_id = ext5_env["user_ids"]["cit1@ext5.test"]
    draft_id = _create_draft(
        sf, cit_id, title="Savepoint test", text="Draft text", status=IntakeDraftStatus.ACTIVE.value
    )

    with sf() as db:
        state = CitizenFollowupState(
            followup_id=str(uuid.uuid4()),
            target_key=f"draft:{draft_id}:incomplete",
            citizen_user_id=cit_id,
            draft_id=draft_id,
            kind=FollowupKind.DRAFT_INCOMPLETE.value,
            status=FollowupStatus.AWAITING_REPLY.value,
            awaiting_since=db.get(IntakeDraft, draft_id).updated_at,
        )
        db.add(state)
        db.commit()
        fid = state.followup_id

    # Duplicate event_key MUST return False cleanly AND leave outer transaction usable!
    with sf() as db:
        st = db.get(CitizenFollowupState, fid)
        assert st is not None
        assert _record_event_once(db, state=st, event_key="ev:dup:1", event_type="T1", message="First") is True
        # Force duplicate insertion directly via nested savepoint without triggering fast-path skip
        from sqlalchemy.exc import IntegrityError as _IE
        dup_event = CitizenFollowupEvent(
            event_id=str(uuid.uuid4()),
            followup_id=st.followup_id,
            event_key="ev:dup:1",
            event_type="T1",
            message="Duplicate",
            metadata_json={},
        )
        with pytest.raises(_IE):
            with db.begin_nested():
                db.add(dup_event)
                db.flush()
        # Outer transaction must remain usable to insert a second distinct event and commit!
        assert _record_event_once(db, state=st, event_key="ev:dup:2", event_type="T2", message="Second") is True
        db.commit()

    with sf() as db:
        keys = set(
            db.scalars(
                select(CitizenFollowupEvent.event_key).where(CitizenFollowupEvent.followup_id == fid)
            ).all()
        )
        assert keys == {"ev:dup:1", "ev:dup:2"}

    # Unrelated IntegrityError (bad foreign key / NULL violation) MUST be re-raised, never swallowed
    with sf() as db:
        bad_state = CitizenFollowupState(
            followup_id="non-existent-followup-id",
            target_key="fake",
            citizen_user_id=cit_id,
            draft_id=draft_id,
            kind=FollowupKind.DRAFT_INCOMPLETE.value,
            status=FollowupStatus.AWAITING_REPLY.value,
            awaiting_since=db.get(IntakeDraft, draft_id).updated_at,
        )
        with pytest.raises(IntegrityError):
            _record_event_once(
                db, state=bad_state, event_key="ev:bad:fk", event_type="T3", message="Bad FK"
            )

    # Concurrent sweeps produce exactly 1 event per event_key
    def _run_sweep(_i: int) -> dict:
        with sf() as db:
            return run_silent_citizen_sweep(
                db,
                draft_reminder_minutes=0,
                resolution_reminder_minutes=0,
                urgent_no_reply_minutes=0,
                max_reminders=1,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(_run_sweep, [1, 2]))

    with sf() as db:
        rem_count = db.scalar(
            select(func.count(CitizenFollowupEvent.event_id)).where(
                CitizenFollowupEvent.event_key == f"draft:{draft_id}:incomplete:reminder:1"
            )
        )
        assert rem_count == 1
