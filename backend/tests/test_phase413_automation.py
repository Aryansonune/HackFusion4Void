"""Phase 4.13 tests: deterministic rule engine, approval-gated proposals, RBAC & idempotency."""

from datetime import timedelta
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select

from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    ActionProposalStatus,
    AuditLog,
    AutomationActionProposal,
    AutomationActionType,
    AutomationTask,
    Grievance,
    GrievanceStatus,
    User,
    UserRole,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase413AutomationJwtSecretKey_StrongEntropy_12345"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


@pytest.fixture()
def automation_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase413_automation.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)

    command.upgrade(_build_alembic_cfg(db_url), "head")
    engine = create_db_engine(db_url)
    SessionLocal = create_session_factory(engine)

    g_breached_id = "00000000-0000-0000-0000-000000004131"
    g_at_risk_id = "00000000-0000-0000-0000-000000004133"
    g_sens_id = "00000000-0000-0000-0000-000000004132"

    with SessionLocal() as db:
        ingest_datasets(db, DATASET_DIR)
        now = utc_now()
        cit = User(
            user_id="u-cit-413",
            email="cit413@example.com",
            password_hash=hash_password("CitizenPass#123"),
            full_name="Citizen 413",
            role=UserRole.CITIZEN.value,
            is_active=True,
        )
        off_d002 = User(
            user_id="u-off-d002-413",
            email="off.d002.413@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Officer D002",
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
        )
        off_d002_sens = User(
            user_id="u-off-d002-sens-413",
            email="off.d002.sens.413@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Sensitive Officer D002",
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=True,
            is_active=True,
        )
        off_d001 = User(
            user_id="u-off-d001-413",
            email="off.d001.413@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Officer D001",
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
        )
        admin = User(
            user_id="u-adm-413",
            email="adm413@example.com",
            password_hash=hash_password("AdminPass#123"),
            full_name="Admin 413",
            role=UserRole.ADMIN.value,
            can_handle_sensitive=False,
            is_active=True,
        )
        db.add_all([cit, off_d002, off_d002_sens, off_d001, admin])
        db.flush()

        # 1. Breached SLA grievance in D002
        db.add(
            Grievance(
                grievance_id=g_breached_id,
                citizen_user_id=cit.user_id,
                title="Overdue water supply complaint",
                complaint_text="Citizen Ramesh phone 9876543210 reports no water in Ward 4.",
                input_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Ward 4",
                citizen_confirmed=True,
                category_id="C004",
                department_id="D002",
                policy_category="Water Supply",
                policy_subcategory="Irregular Supply",
                policy_department_id="D002",
                policy_department_name="Water Supply Department",
                policy_sla_days=5,
                policy_sensitive=False,
                policy_identity_hiding=False,
                policy_default_priority="P2",
                policy_routing_mode="STANDARD_ELIGIBLE",
                policy_note="Standard SLA.",
                policy_requires_human_review=False,
                policy_auto_resolution_allowed=False,
                policy_auto_close_allowed=False,
                status=GrievanceStatus.ASSIGNED.value,
                priority="HIGH",
                idempotency_key=f"auto-g1-{uuid.uuid4()}",
                idempotency_request_hash="a" * 64,
                created_at=now - timedelta(days=6),
                sla_due_at=now - timedelta(days=1),
                updated_at=now,
            )
        )
        # 2. AT_RISK SLA grievance in D002 (80% utilization -> AT_RISK)
        db.add(
            Grievance(
                grievance_id=g_at_risk_id,
                citizen_user_id=cit.user_id,
                title="Near-breach pipeline leak",
                complaint_text="Pipeline leak near Sector 2.",
                input_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Sector 2",
                citizen_confirmed=True,
                category_id="C004",
                department_id="D002",
                policy_category="Water Supply",
                policy_subcategory="Pipeline Leak",
                policy_department_id="D002",
                policy_department_name="Water Supply Department",
                policy_sla_days=5,
                policy_sensitive=False,
                policy_identity_hiding=False,
                policy_default_priority="P2",
                policy_routing_mode="STANDARD_ELIGIBLE",
                policy_note="Standard SLA.",
                policy_requires_human_review=False,
                policy_auto_resolution_allowed=False,
                policy_auto_close_allowed=False,
                status=GrievanceStatus.ASSIGNED.value,
                priority="MEDIUM",
                idempotency_key=f"auto-g3-{uuid.uuid4()}",
                idempotency_request_hash="c" * 64,
                created_at=now - timedelta(hours=80),
                sla_due_at=now + timedelta(hours=20),
                updated_at=now,
            )
        )
        # 3. Sensitive grievance in D002
        db.add(
            Grievance(
                grievance_id=g_sens_id,
                citizen_user_id=cit.user_id,
                title="Sensitive water staff complaint",
                complaint_text="Sensitive staff misconduct report.",
                input_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Ward 2",
                citizen_confirmed=True,
                category_id="C004",
                department_id="D002",
                policy_category="Water Supply",
                policy_subcategory="Staff Conduct",
                policy_department_id="D002",
                policy_department_name="Water Supply Department",
                policy_sla_days=3,
                policy_sensitive=True,
                policy_identity_hiding=True,
                policy_default_priority="P1",
                policy_routing_mode="HUMAN_REVIEW_REQUIRED",
                policy_note="Sensitive grievance.",
                policy_requires_human_review=True,
                policy_auto_resolution_allowed=False,
                policy_auto_close_allowed=False,
                status=GrievanceStatus.ASSIGNED.value,
                priority="HIGH",
                idempotency_key=f"auto-g2-{uuid.uuid4()}",
                idempotency_request_hash="b" * 64,
                created_at=now - timedelta(days=1),
                sla_due_at=now + timedelta(days=2),
                updated_at=now,
            )
        )
        db.commit()

    def _override_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            tokens = {
                "citizen": create_access_token(
                    user_id="u-cit-413",
                    role=UserRole.CITIZEN.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "officer_d002": create_access_token(
                    user_id="u-off-d002-413",
                    role=UserRole.OFFICER.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "officer_d002_sens": create_access_token(
                    user_id="u-off-d002-sens-413",
                    role=UserRole.OFFICER.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "officer_d001": create_access_token(
                    user_id="u-off-d001-413",
                    role=UserRole.OFFICER.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "admin": create_access_token(
                    user_id="u-adm-413",
                    role=UserRole.ADMIN.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
            }
            yield {
                "client": client,
                "SessionLocal": SessionLocal,
                "engine": engine,
                "tokens": tokens,
                "g_breached_id": g_breached_id,
                "g_at_risk_id": g_at_risk_id,
                "g_sens_id": g_sens_id,
            }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_migration_0016_creates_automation_tables(automation_env):
    insp = inspect(automation_env["engine"])
    tables = set(insp.get_table_names())
    assert "automation_tasks" in tables
    assert "automation_action_proposals" in tables
    assert "automation_execution_events" in tables


def test_sla_breached_generates_escalation_action(automation_env):
    client: TestClient = automation_env["client"]
    off_token = automation_env["tokens"]["officer_d002"]
    g_id = automation_env["g_breached_id"]

    resp = client.post(
        f"/api/v1/grievances/{g_id}/automation/evaluate",
        json={"create_tasks": True, "create_proposals": True},
        headers=_auth(off_token),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert any(m["rule_id"] == "RULE_SLA_BREACHED_ESCALATION" for m in data["matched_rules"])
    assert any(p["action_type"] == "RECOMMEND_ESCALATION" for p in data["proposals"])
    assert any(t["task_type"] == "ESCALATION_REVIEW" for t in data["tasks"])


def test_sla_at_risk_generates_follow_up_action(automation_env):
    client: TestClient = automation_env["client"]
    off_token = automation_env["tokens"]["officer_d002"]
    g_id = automation_env["g_at_risk_id"]

    resp = client.post(
        f"/api/v1/grievances/{g_id}/automation/evaluate",
        json={"create_tasks": True, "create_proposals": True},
        headers=_auth(off_token),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert any(m["rule_id"] == "RULE_SLA_AT_RISK_FOLLOW_UP" for m in data["matched_rules"])
    assert any(p["action_type"] == "CREATE_FOLLOW_UP_TASK" for p in data["proposals"])
    assert any(t["task_type"] == "SLA_FOLLOW_UP" for t in data["tasks"])


def test_rule_evaluation_and_manual_proposal_idempotency(automation_env):
    client: TestClient = automation_env["client"]
    SessionLocal = automation_env["SessionLocal"]
    off_token = automation_env["tokens"]["officer_d002"]
    g_id = automation_env["g_breached_id"]

    first = client.post(
        f"/api/v1/grievances/{g_id}/automation/evaluate",
        json={"create_tasks": True, "create_proposals": True},
        headers=_auth(off_token),
    )
    assert first.status_code == 200
    assert first.json()["tasks_created"] >= 1
    assert first.json()["proposals_created"] >= 1

    second = client.post(
        f"/api/v1/grievances/{g_id}/automation/evaluate",
        json={"create_tasks": True, "create_proposals": True},
        headers=_auth(off_token),
    )
    assert second.status_code == 200
    assert second.json()["tasks_created"] == 0
    assert second.json()["proposals_created"] == 0

    # Manual proposal with identical idempotency_key returns the same proposal_id
    idem = f"manual-idem-{uuid.uuid4()}"
    p1 = client.post(
        f"/api/v1/grievances/{g_id}/automation/proposals",
        json={
            "action_type": AutomationActionType.REQUEST_MISSING_EVIDENCE.value,
            "reason": "Attach ward pressure reading.",
            "priority": "MEDIUM",
            "idempotency_key": idem,
        },
        headers=_auth(off_token),
    )
    p2 = client.post(
        f"/api/v1/grievances/{g_id}/automation/proposals",
        json={
            "action_type": AutomationActionType.REQUEST_MISSING_EVIDENCE.value,
            "reason": "Attach ward pressure reading.",
            "priority": "MEDIUM",
            "idempotency_key": idem,
        },
        headers=_auth(off_token),
    )
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["proposal_id"] == p2.json()["proposal_id"]

    with SessionLocal() as db:
        tasks = list(
            db.scalars(select(AutomationTask).where(AutomationTask.grievance_id == g_id)).all()
        )
        assert len(tasks) == first.json()["tasks_created"]


def test_rbac_citizen_cross_dept_and_sensitive_denied_403(automation_env):
    client: TestClient = automation_env["client"]
    tokens = automation_env["tokens"]
    g_id = automation_env["g_breached_id"]
    g_sens_id = automation_env["g_sens_id"]

    # Citizen denied
    assert (
        client.post(
            f"/api/v1/grievances/{g_id}/automation/evaluate",
            headers=_auth(tokens["citizen"]),
        ).status_code
        == 403
    )
    assert (
        client.get("/api/v1/automation/tasks", headers=_auth(tokens["citizen"])).status_code == 403
    )

    # Cross-department officer denied
    assert (
        client.post(
            f"/api/v1/grievances/{g_id}/automation/evaluate",
            headers=_auth(tokens["officer_d001"]),
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/grievances/{g_id}/automation/history",
            headers=_auth(tokens["officer_d001"]),
        ).status_code
        == 403
    )

    # Non-sensitive officer denied on sensitive grievance
    assert (
        client.post(
            f"/api/v1/grievances/{g_sens_id}/automation/evaluate",
            headers=_auth(tokens["officer_d002"]),
        ).status_code
        == 403
    )


def test_execution_reauthorization_deactivated_or_revoked_clearance(automation_env):
    client: TestClient = automation_env["client"]
    SessionLocal = automation_env["SessionLocal"]
    tokens = automation_env["tokens"]
    g_sens_id = automation_env["g_sens_id"]

    # Sensitive-cleared officer creates & approves proposal on sensitive grievance
    prop = client.post(
        f"/api/v1/grievances/{g_sens_id}/automation/proposals",
        json={
            "action_type": AutomationActionType.CREATE_FOLLOW_UP_TASK.value,
            "reason": "Sensitive supervisor check.",
            "priority": "HIGH",
        },
        headers=_auth(tokens["officer_d002_sens"]),
    )
    assert prop.status_code == 200
    prop_id = prop.json()["proposal_id"]

    assert (
        client.post(
            f"/api/v1/automation/proposals/{prop_id}/review",
            json={"decision": "APPROVED"},
            headers=_auth(tokens["officer_d002_sens"]),
        ).status_code
        == 200
    )

    # 1. Revoke sensitive clearance after approval -> execution must fail with 403
    with SessionLocal() as db:
        u = db.get(User, "u-off-d002-sens-413")
        assert u is not None
        u.can_handle_sensitive = False
        db.commit()

    revoked_exec = client.post(
        f"/api/v1/automation/proposals/{prop_id}/execute",
        headers=_auth(tokens["officer_d002_sens"]),
    )
    assert revoked_exec.status_code == 403

    # 2. Deactivate officer after approval -> execution must fail with 401/403
    with SessionLocal() as db:
        u = db.get(User, "u-off-d002-sens-413")
        assert u is not None
        u.can_handle_sensitive = True
        u.is_active = False
        db.commit()

    deactivated_exec = client.post(
        f"/api/v1/automation/proposals/{prop_id}/execute",
        headers=_auth(tokens["officer_d002_sens"]),
    )
    assert deactivated_exec.status_code in {401, 403}

    # Proposal remains APPROVED (not executed)
    with SessionLocal() as db:
        p = db.get(AutomationActionProposal, prop_id)
        assert p is not None
        assert p.status == ActionProposalStatus.APPROVED.value


@pytest.mark.parametrize(
    "terminal_status",
    [
        GrievanceStatus.RESOLVED.value,
        GrievanceStatus.REJECTED.value,
        GrievanceStatus.CLOSED.value,
    ],
)
def test_terminal_grievance_state_blocks_execution_409(automation_env, terminal_status: str):
    client: TestClient = automation_env["client"]
    SessionLocal = automation_env["SessionLocal"]
    off_token = automation_env["tokens"]["officer_d002"]
    g_id = automation_env["g_breached_id"]

    prop = client.post(
        f"/api/v1/grievances/{g_id}/automation/proposals",
        json={
            "action_type": AutomationActionType.CREATE_FOLLOW_UP_TASK.value,
            "reason": "Follow up on field team.",
            "priority": "HIGH",
        },
        headers=_auth(off_token),
    )
    assert prop.status_code == 200
    prop_id = prop.json()["proposal_id"]

    assert (
        client.post(
            f"/api/v1/automation/proposals/{prop_id}/review",
            json={"decision": "APPROVED"},
            headers=_auth(off_token),
        ).status_code
        == 200
    )

    with SessionLocal() as db:
        g = db.get(Grievance, g_id)
        assert g is not None
        g.status = terminal_status
        db.commit()

    fail_exec = client.post(
        f"/api/v1/automation/proposals/{prop_id}/execute",
        headers=_auth(off_token),
    )
    assert fail_exec.status_code == 409

    with SessionLocal() as db:
        prop_row = db.get(AutomationActionProposal, prop_id)
        assert prop_row is not None
        assert prop_row.status == ActionProposalStatus.FAILED.value


def test_approval_execution_rejection_and_audit_excludes_pii(automation_env):
    client: TestClient = automation_env["client"]
    SessionLocal = automation_env["SessionLocal"]
    off_token = automation_env["tokens"]["officer_d002"]
    g_id = automation_env["g_breached_id"]

    eval_resp = client.post(
        f"/api/v1/grievances/{g_id}/automation/evaluate",
        json={"create_tasks": True, "create_proposals": True},
        headers=_auth(off_token),
    )
    assert eval_resp.status_code == 200
    prop_id = eval_resp.json()["proposals"][0]["proposal_id"]

    # Cannot execute before approval
    assert (
        client.post(
            f"/api/v1/automation/proposals/{prop_id}/execute",
            headers=_auth(off_token),
        ).status_code
        == 409
    )

    # Approve and execute
    assert (
        client.post(
            f"/api/v1/automation/proposals/{prop_id}/review",
            json={"decision": "APPROVED", "review_comment": "Proceed with escalation review."},
            headers=_auth(off_token),
        ).status_code
        == 200
    )
    exec_resp = client.post(
        f"/api/v1/automation/proposals/{prop_id}/execute",
        headers=_auth(off_token),
    )
    assert exec_resp.status_code == 200
    assert exec_resp.json()["status"] == ActionProposalStatus.EXECUTED.value

    # Re-execution blocked (409)
    assert (
        client.post(
            f"/api/v1/automation/proposals/{prop_id}/execute",
            headers=_auth(off_token),
        ).status_code
        == 409
    )

    # Empty/whitespace reject comment fails validation (422)
    p2_id = client.post(
        f"/api/v1/grievances/{g_id}/automation/proposals",
        json={
            "action_type": AutomationActionType.REQUEST_MISSING_EVIDENCE.value,
            "reason": "Request ward log.",
            "priority": "MEDIUM",
        },
        headers=_auth(off_token),
    ).json()["proposal_id"]
    assert (
        client.post(
            f"/api/v1/automation/proposals/{p2_id}/review",
            json={"decision": "REJECTED", "review_comment": "   "},
            headers=_auth(off_token),
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/automation/proposals/{p2_id}/review",
            json={"decision": "REJECTED", "review_comment": "Already verified."},
            headers=_auth(off_token),
        ).status_code
        == 200
    )

    # Verify audit trail excludes raw citizen PII (name/phone/complaint text) and grievance status unchanged
    with SessionLocal() as db:
        g = db.get(Grievance, g_id)
        assert g is not None
        assert g.status == GrievanceStatus.ASSIGNED.value

        audits = list(
            db.scalars(
                select(AuditLog).where(AuditLog.action.like("AUTOMATION_%"))
            ).all()
        )
        actions = {a.action for a in audits}
        assert {
            "AUTOMATION_RULES_EVALUATED",
            "AUTOMATION_TASK_CREATED",
            "AUTOMATION_PROPOSAL_CREATED",
            "AUTOMATION_PROPOSAL_REVIEWED",
            "AUTOMATION_PROPOSAL_EXECUTED",
        }.issubset(actions)
        for row in audits:
            blob = f"{row.summary} {row.metadata_json}"
            assert "9876543210" not in blob
            assert "Ramesh" not in blob
            assert "cit413@example.com" not in blob
