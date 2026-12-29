"""Phase 8 focused tests for V4 escalation timers."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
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
    AuditLog,
    Grievance,
    GrievancePolicyReconciliation,
    GrievancePolicyState,
    GrievanceStatus,
    User,
    UserRole,
)
from app.services.escalation_timer_service import (
    EscalationLevel,
    EscalationTriggerType,
    advance_escalation_level,
    evaluate_escalation_state,
    parse_escalation_hours,
)
from app.services.policy_activation_service import activate_policy_version
from app.services.policy_import_service import import_policy_snapshot

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "test-only-ext1-phase8-escalation-secret-32!"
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
def phase8_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase8_escalation.db"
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


def test_parse_escalation_hours_defaults_and_validation():
    default_win = parse_escalation_hours(None)
    assert (default_win.supervisor_hours, default_win.senior_hours) == (24, 12)
    assert default_win.is_default is True

    v4_win = parse_escalation_hours("12|6")
    assert (v4_win.supervisor_hours, v4_win.senior_hours) == (12, 6)
    assert v4_win.is_default is False

    for bad in ("0|12", "12|0", "-5|12", "12", "abc|def", "12|6|3"):
        with pytest.raises(ValueError):
            parse_escalation_hours(bad)


def test_v4_escalation_ladder_idempotency_and_human_intervention(phase8_env):
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    client, sf = phase8_env
    with sf() as db:
        admin = User(
            email="admin-p8@test.local",
            full_name="Admin P8",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        cit = User(
            email="cit-p8@test.local",
            full_name="Citizen P8",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, cit])
        db.commit()
        admin_id = admin.user_id

        for ver in ("V2", "V3", "V4"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
                import_request_id=f"p8-imp-{ver}",
            )
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V4", admin_user_id=admin_id)

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "cit-p8@test.local", "password": "StrongTestPassword!123"},
    )
    assert login.status_code == 200
    cit_hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # C001 under V4 has escalation_hours = "12|6"
    sub = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p8-sub-c001"},
        json={
            "category_id": "C001",
            "title": "Deep pothole escalating under V4 timers",
            "complaint_text": "Large road crater requiring timely escalation verification under V4.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Shivajinagar",
            "confirm_submission": True,
            "answers_json": {
                "landmark": "Main Chowk",
                "access_blocked": True,
                "days_seen": 5,
            },
        },
    )
    assert sub.status_code == 201, sub.text
    gid = sub.json()["grievance_id"]

    t0 = datetime.now(timezone.utc)
    with sf() as db:
        g_orig = db.get(Grievance, gid)
        assert g_orig is not None
        orig_created = g_orig.created_at
        orig_due = g_orig.sla_due_at
        state = db.get(GrievancePolicyState, gid)
        assert state is not None
        assert state.effective_escalation_hours == "12|6"

        # 1. SLA_MISSED before deadline does NOT advance
        early = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.SLA_MISSED,
            trigger_id="sla-check-early",
            now_utc=t0 + timedelta(hours=1),
        )
        assert early.advanced is False
        assert early.to_level == EscalationLevel.DUTY_OFFICER.value

        # 2. DISPUTE advances DUTY_OFFICER (0) -> SUPERVISOR (1) with +12h timer
        t_dispute = t0 + timedelta(hours=2)
        esc1 = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.DISPUTE,
            trigger_id="dispute-1",
            now_utc=t_dispute,
        )
        assert esc1.advanced is True
        assert esc1.from_level == 0
        assert esc1.to_level == 1
        assert abs((esc1.new_deadline_at - (t_dispute + timedelta(hours=12))).total_seconds()) < 1.0

        # 3. Duplicate trigger is skipped idempotently
        esc1_dup = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.DISPUTE,
            trigger_id="dispute-1",
            now_utc=t_dispute + timedelta(minutes=5),
        )
        assert esc1_dup.advanced is False
        assert esc1_dup.duplicate_skipped is True
        assert esc1_dup.to_level == 1

        # 4. Missed supervisor deadline advances SUPERVISOR (1) -> SENIOR_OFFICER (2) with +6h timer
        t_miss_sup = t_dispute + timedelta(hours=13)
        esc2 = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.SLA_MISSED,
            trigger_id="sup-missed-1",
            now_utc=t_miss_sup,
        )
        assert esc2.advanced is True
        assert esc2.from_level == 1
        assert esc2.to_level == 2
        assert abs((esc2.new_deadline_at - (t_miss_sup + timedelta(hours=6))).total_seconds()) < 1.0
        assert esc2.flagged_human_intervention is False

        # 5. Missed senior officer deadline flags human intervention without erasing history
        t_miss_sen = t_miss_sup + timedelta(hours=7)
        esc3 = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.SLA_MISSED,
            trigger_id="sen-missed-1",
            now_utc=t_miss_sen,
        )
        assert esc3.advanced is False
        assert esc3.to_level == 2
        assert esc3.flagged_human_intervention is True

        # Verify evaluation preserves original timestamps, full deadline timeline, and flag
        status_now = evaluate_escalation_state(db, gid, now_utc=t_miss_sen)
        assert status_now.current_level == 2
        assert status_now.current_level_label == "SENIOR_OFFICER"
        assert status_now.needs_human_intervention is True
        assert len(status_now.deadline_history) == 3

        g_after = db.get(Grievance, gid)
        assert g_after is not None
        assert g_after.created_at == orig_created
        assert g_after.sla_due_at == orig_due

        # Verify privacy-safe audit entries recorded
        audits = list(
            db.scalars(
                select(AuditLog).where(AuditLog.action == "SLA_ESCALATION_ADVANCED")
            ).all()
        )
        assert len(audits) == 3
        for a in audits:
            assert "Large road crater" not in f"{a.summary} {a.metadata_json}"


def test_legacy_default_and_terminal_status_guards(phase8_env):
    _, sf = phase8_env
    created = datetime.now(timezone.utc) - timedelta(days=5)
    with sf() as db:
        cit = User(
            email="cit-p8-leg@test.local",
            full_name="Citizen Legacy",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add(cit)
        db.flush()
        legacy = Grievance(
            citizen_user_id=cit.user_id,
            idempotency_key="p8-legacy-1",
            idempotency_request_hash="b" * 64,
            category_id="C001",
            department_id="D001",
            policy_category="Roads",
            policy_subcategory="Pothole",
            policy_department_id="D001",
            policy_department_name="Public Works",
            policy_sla_days=2,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="MEDIUM",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Legacy fixture",
            citizen_confirmed=True,
            title="Legacy complaint for escalation defaults",
            complaint_text="Testing 24|12 documented default without policy state.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Old Town",
            status=GrievanceStatus.IN_PROGRESS.value,
            priority="MEDIUM",
            sla_due_at=created + timedelta(days=2),
            created_at=created,
            updated_at=created,
        )
        db.add(legacy)
        db.commit()
        leg_id = legacy.grievance_id

        st = evaluate_escalation_state(db, leg_id)
        assert st.is_legacy_default is True
        assert (st.windows.supervisor_hours, st.windows.senior_hours) == (24, 12)
        assert st.is_overdue is True

        # Escalates using 24h supervisor default
        res = advance_escalation_level(
            db,
            grievance_id=leg_id,
            trigger_type=EscalationTriggerType.SLA_MISSED,
            trigger_id="leg-miss-1",
            now_utc=datetime.now(timezone.utc),
        )
        assert res.advanced is True
        assert res.to_level == 1

        # Mark RESOLVED -> further escalation triggers are ignored
        legacy.status = GrievanceStatus.RESOLVED.value
        db.commit()
        term = advance_escalation_level(
            db,
            grievance_id=leg_id,
            trigger_type=EscalationTriggerType.DISPUTE,
            trigger_id="post-resolved-dispute",
            now_utc=datetime.now(timezone.utc),
        )
        assert term.advanced is False
        assert term.to_level == 1
        assert len(
            db.scalars(
                select(GrievancePolicyReconciliation).where(
                    GrievancePolicyReconciliation.grievance_id == leg_id
                )
            ).all()
        ) == 1


def test_dispute_and_sla_missed_full_workflow_integration(phase8_env):
    """End-to-end Extension 07 flow: dispute -> reassign -> notify -> persisted next deadline -> human intervention."""
    if not OFFICIAL_ZIP_EXTRACTED.exists():
        pytest.skip("Extracted official policy ZIP directory not present.")

    from app.models.autonomous_routing import SystemNotification
    from app.models.grievance_assignment import GrievanceAssignment
    from app.services.action_webhook_service import dispatch_mock_sla_escalation

    client, sf = phase8_env
    with sf() as db:
        admin = User(
            email="admin-p8-int@test.local",
            full_name="Admin P8 Int",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        cit = User(
            email="cit-p8-int@test.local",
            full_name="Citizen P8 Int",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, cit])
        db.commit()
        admin_id = admin.user_id

        for ver in ("V2", "V3", "V4"):
            d = _load_official_folder(OFFICIAL_ZIP_EXTRACTED / ver)
            import_policy_snapshot(
                db,
                version_code=ver,
                department_directory_bytes=d["department_directory"],
                fields_bytes=d["fields"],
                category_master_bytes=d["grievance_category_master"],
                local_rules_bytes=d["local_rules"],
                import_request_id=f"p8-int-imp-{ver}",
            )
        activate_policy_version(db, version_code="V2", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V3", admin_user_id=admin_id)
        activate_policy_version(db, version_code="V4", admin_user_id=admin_id)

        off1 = User(
            email="off1-d021@test.local",
            full_name="Duty Officer D021",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D021",
            is_active=True,
            token_version=1,
        )
        off2 = User(
            email="off2-d021@test.local",
            full_name="Supervisor Officer D021",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D021",
            is_active=True,
            token_version=1,
        )
        db.add_all([off1, off2])
        db.commit()
        off1_id, off2_id = off1.user_id, off2.user_id

    cit_login = client.post(
        "/api/v1/auth/login",
        json={"email": "cit-p8-int@test.local", "password": "StrongTestPassword!123"},
    )
    assert cit_login.status_code == 200
    cit_hdr = {"Authorization": f"Bearer {cit_login.json()['access_token']}"}

    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin-p8-int@test.local", "password": "StrongTestPassword!123"},
    )
    assert admin_login.status_code == 200
    admin_hdr = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    sub = client.post(
        "/api/v1/grievances",
        headers={**cit_hdr, "Idempotency-Key": "p8-int-sub"},
        json={
            "category_id": "C001",
            "title": "Pothole case testing full dispute escalation",
            "complaint_text": "Verifying dispute reopens same ID, reassigns, notifies, and persists deadline.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Bus Stand Road",
            "confirm_submission": True,
            "answers_json": {"landmark": "Depot Gate", "access_blocked": True, "days_seen": 4},
        },
    )
    assert sub.status_code == 201, sub.text
    gid = sub.json()["grievance_id"]

    # Assign off1 and mark RESOLVED so citizen can dispute it
    with sf() as db:
        g = db.get(Grievance, gid)
        assert g is not None
        orig_created = g.created_at
        orig_due = g.sla_due_at
        g.status = GrievanceStatus.RESOLVED.value
        g.resolution_summary = "Temporary cold patch applied."
        g.resolution_actor = "HUMAN_OFFICER"
        g.resolved_at = datetime.now(timezone.utc)
        existing_a = db.scalars(
            select(GrievanceAssignment).where(
                GrievanceAssignment.grievance_id == gid,
                GrievanceAssignment.is_active.is_(True),
            )
        ).all()
        for row in existing_a:
            row.is_active = False
            row.ended_at = datetime.now(timezone.utc)
            row.ended_reason = "REASSIGNED"
        db.flush()
        db.add(
            GrievanceAssignment(
                grievance_id=gid,
                officer_user_id=off1_id,
                department_id="D021",
                assigned_by_user_id=admin_id,
                assigned_by_actor_type="ADMIN",
                assignment_reason="Initial duty officer",
                is_active=True,
            )
        )
        db.commit()

    # 1. Citizen disputes via real endpoint -> same ID reopened, escalated to SUPERVISOR (1)
    r_disp = client.post(
        f"/api/v1/grievances/{gid}/dispute",
        headers=cit_hdr,
        json={"reason": "Cold patch washed away the same evening."},
    )
    assert r_disp.status_code == 200, r_disp.text
    assert r_disp.json()["grievance_id"] == gid
    assert r_disp.json()["status"] == "DISPUTED"

    # 2. Replaying dispute returns 409 and does NOT advance a second time
    r_disp_replay = client.post(
        f"/api/v1/grievances/{gid}/dispute",
        headers=cit_hdr,
        json={"reason": "Cold patch washed away the same evening."},
    )
    assert r_disp_replay.status_code == 409

    # 3. Verify reassignment to off2, 1 mock notification, persisted next deadline, original fields intact
    with sf() as db:
        active_asgn = db.scalar(
            select(GrievanceAssignment).where(
                GrievanceAssignment.grievance_id == gid,
                GrievanceAssignment.is_active.is_(True),
            )
        )
        assert active_asgn is not None
        assert active_asgn.officer_user_id == off2_id

        notifs = list(
            db.scalars(
                select(SystemNotification).where(
                    SystemNotification.grievance_id == gid,
                    SystemNotification.notification_type.in_(
                        ["SLA_ESCALATION", "HUMAN_INTERVENTION_REQUIRED"]
                    ),
                )
            ).all()
        )
        assert len(notifs) == 1
        assert notifs[0].notification_type == "SLA_ESCALATION"
        assert notifs[0].recipient_user_id == off2_id
        assert notifs[0].metadata_json["is_mock"] is True

        g_check = db.get(Grievance, gid)
        assert g_check is not None
        assert g_check.created_at == orig_created
        assert g_check.sla_due_at == orig_due

        state = db.get(GrievancePolicyState, gid)
        assert state is not None
        sup_deadline = state.effective_sla_due_at

    # 4. Authorized GET /escalation exposes level 1 (SUPERVISOR) and persisted next deadline
    r_esc_1 = client.get(f"/api/v1/grievances/{gid}/escalation", headers=admin_hdr)
    assert r_esc_1.status_code == 200, r_esc_1.text
    assert r_esc_1.json()["current_level"] == 1
    assert r_esc_1.json()["current_level_label"] == "SUPERVISOR"
    assert r_esc_1.json()["needs_human_intervention"] is False
    assert len(r_esc_1.json()["deadline_history"]) == 2

    # 5. Citizen endpoint exposes updated effective SLA deadline
    r_cit = client.get(f"/api/v1/grievances/{gid}", headers=cit_hdr)
    assert r_cit.status_code == 200
    assert r_cit.json()["sla"]["based_on_policy_snapshot"] is True

    # 6. SLA missed AFTER supervisor deadline via real dispatch_mock_sla_escalation -> SENIOR_OFFICER (2)
    with sf() as db:
        admin_user = db.get(User, admin_id)
        assert admin_user is not None
        sup_dt = sup_deadline if sup_deadline.tzinfo else sup_deadline.replace(tzinfo=timezone.utc)
        dispatch_mock_sla_escalation(
            db,
            user=admin_user,
            grievance_id=gid,
            now_utc=sup_dt + timedelta(hours=1),
        )
        notifs_2 = list(
            db.scalars(
                select(SystemNotification).where(
                    SystemNotification.grievance_id == gid,
                    SystemNotification.notification_type.in_(
                        ["SLA_ESCALATION", "HUMAN_INTERVENTION_REQUIRED"]
                    ),
                )
            ).all()
        )
        assert len(notifs_2) == 2

        # 7. Senior officer misses deadline -> flags human intervention + emits HUMAN_INTERVENTION_REQUIRED
        sen_res = advance_escalation_level(
            db,
            grievance_id=gid,
            trigger_type=EscalationTriggerType.SLA_MISSED,
            trigger_id="sen-timeout-int",
            now_utc=sup_dt + timedelta(hours=8),
        )
        assert sen_res.flagged_human_intervention is True
        notifs_3 = list(
            db.scalars(
                select(SystemNotification).where(
                    SystemNotification.grievance_id == gid,
                    SystemNotification.notification_type.in_(
                        ["SLA_ESCALATION", "HUMAN_INTERVENTION_REQUIRED"]
                    ),
                )
                .order_by(SystemNotification.created_at.asc())
            ).all()
        )
        assert len(notifs_3) == 3
        assert notifs_3[-1].notification_type == "HUMAN_INTERVENTION_REQUIRED"

    r_esc_2 = client.get(f"/api/v1/grievances/{gid}/escalation", headers=admin_hdr)
    assert r_esc_2.status_code == 200
    assert r_esc_2.json()["current_level"] == 2
    assert r_esc_2.json()["current_level_label"] == "SENIOR_OFFICER"
    assert r_esc_2.json()["needs_human_intervention"] is True
    assert len(r_esc_2.json()["deadline_history"]) == 3


def test_escalation_rollback_atomicity_on_notification_failure(phase8_env, monkeypatch):
    """Exception inside notification emission rolls back deadline, assignment, and reconciliation."""
    import app.services.escalation_timer_service as esc_mod
    from app.models.grievance_assignment import GrievanceAssignment

    client, sf = phase8_env
    created = datetime.now(timezone.utc) - timedelta(days=4)
    with sf() as db:
        admin = User(
            email="admin-p8-rb@test.local",
            full_name="Admin RB",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        cit = User(
            email="cit-p8-rb@test.local",
            full_name="Cit RB",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        off1 = User(
            email="off1-p8-rb@test.local",
            full_name="Off 1",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D001",
            is_active=True,
            token_version=1,
        )
        off2 = User(
            email="off2-p8-rb@test.local",
            full_name="Off 2",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D001",
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, cit, off1, off2])
        db.flush()
        g = Grievance(
            citizen_user_id=cit.user_id,
            idempotency_key="p8-rb-1",
            idempotency_request_hash="c" * 64,
            category_id="C001",
            department_id="D001",
            policy_category="Roads",
            policy_subcategory="Pothole",
            policy_department_id="D001",
            policy_department_name="Public Works",
            policy_sla_days=2,
            policy_sensitive=False,
            policy_identity_hiding=False,
            policy_default_priority="MEDIUM",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Rollback fixture",
            citizen_confirmed=True,
            title="Rollback atomicity grievance",
            complaint_text="Testing transaction rollback when notification creation fails.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Station Road",
            status=GrievanceStatus.IN_PROGRESS.value,
            priority="MEDIUM",
            sla_due_at=created + timedelta(days=2),
            created_at=created,
            updated_at=created,
        )
        db.add(g)
        db.flush()
        db.add(
            GrievanceAssignment(
                grievance_id=g.grievance_id,
                officer_user_id=off1.user_id,
                department_id="D001",
                assigned_by_user_id=admin.user_id,
                assigned_by_actor_type="ADMIN",
                assignment_reason="Initial owner",
                is_active=True,
            )
        )
        db.commit()
        gid, off1_id = g.grievance_id, off1.user_id

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated notification failure")

    monkeypatch.setattr(esc_mod, "_emit_escalation_notification", _boom)
    with sf() as db:
        with pytest.raises(RuntimeError, match="Simulated notification failure"):
            advance_escalation_level(
                db,
                grievance_id=gid,
                trigger_type=EscalationTriggerType.SLA_MISSED,
                trigger_id="rb-boom-1",
                now_utc=datetime.now(timezone.utc),
            )
        db.rollback()

    with sf() as db:
        active = db.scalar(
            select(GrievanceAssignment).where(
                GrievanceAssignment.grievance_id == gid,
                GrievanceAssignment.is_active.is_(True),
            )
        )
        assert active is not None
        assert active.officer_user_id == off1_id
        assert (
            db.scalars(
                select(GrievancePolicyReconciliation).where(
                    GrievancePolicyReconciliation.grievance_id == gid
                )
            ).all()
            == []
        )
        assert (
            db.scalars(
                select(AuditLog).where(AuditLog.action == "SLA_ESCALATION_ADVANCED")
            ).all()
            == []
        )


def test_escalation_endpoint_authorization_and_sensitive_clearance(phase8_env):
    """Verify RBAC, department scoping, and sensitive clearance on GET /escalation."""
    client, sf = phase8_env
    created = datetime.now(timezone.utc) - timedelta(days=1)
    with sf() as db:
        cit = User(
            email="cit-p8-auth@test.local",
            full_name="Cit Auth",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        off_same_noclear = User(
            email="off-d001-noclear@test.local",
            full_name="Off D001 NoClear",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        off_other = User(
            email="off-d002-auth@test.local",
            full_name="Off D002",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        admin = User(
            email="admin-p8-auth@test.local",
            full_name="Admin Auth",
            password_hash=hash_password("StrongTestPassword!123"),
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([cit, off_same_noclear, off_other, admin])
        db.flush()
        g = Grievance(
            citizen_user_id=cit.user_id,
            idempotency_key="p8-auth-1",
            idempotency_request_hash="d" * 64,
            category_id="C005",
            department_id="D001",
            policy_category="Water Supply",
            policy_subcategory="Quality",
            policy_department_id="D001",
            policy_department_name="Public Works",
            policy_sla_days=2,
            policy_sensitive=True,
            policy_identity_hiding=True,
            policy_default_priority="HIGH",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Protected fixture",
            citizen_confirmed=True,
            title="Protected grievance escalation auth check",
            complaint_text="Testing sensitive clearance and cross-department denial.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Ward 4",
            status=GrievanceStatus.UNDER_HUMAN_REVIEW.value,
            priority="HIGH",
            sla_due_at=created + timedelta(days=2),
            created_at=created,
            updated_at=created,
        )
        db.add(g)
        db.commit()
        gid = g.grievance_id

    def _hdr(email: str) -> dict[str, str]:
        r = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongTestPassword!123"},
        )
        assert r.status_code == 200
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert client.get(f"/api/v1/grievances/{gid}/escalation", headers=_hdr("cit-p8-auth@test.local")).status_code == 403
    assert client.get(f"/api/v1/grievances/{gid}/escalation", headers=_hdr("off-d002-auth@test.local")).status_code == 403
    assert client.get(f"/api/v1/grievances/{gid}/escalation", headers=_hdr("off-d001-noclear@test.local")).status_code == 403
    ok = client.get(f"/api/v1/grievances/{gid}/escalation", headers=_hdr("admin-p8-auth@test.local"))
    assert ok.status_code == 200, ok.text
    assert ok.json()["grievance_id"] == gid
