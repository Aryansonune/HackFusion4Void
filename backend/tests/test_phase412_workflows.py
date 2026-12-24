"""Phase 4.12 tests: LangGraph agent orchestration, durable checkpointing, HITL gates, and RBAC."""

from datetime import timedelta
from pathlib import Path
import subprocess
import sys
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select

from app.agents.orchestration.service import get_orchestration_llm_gateway
from app.ai import (
    AIConfig,
    AIErrorCode,
    AIGatewayError,
    AIProviderName,
    LLMGateway,
    MockLLMProvider,
    MockStep,
)
from app.ai.communication_contracts import CommunicationDraftModelOutput
from app.ai.recommendation_contracts import RecommendationModelOutput
from app.ai.triage_contracts import TriageModelOutput, TriagePriority
from app.api.deps import get_db
from app.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.ingestion.loader import ingest_datasets
from app.main import app
from app.models import (
    AuditLog,
    CitizenCommunication,
    CommunicationDeliveryStatus,
    CommunicationStatus,
    Grievance,
    GrievanceStatus,
    RecommendationStatus,
    ResolutionRecommendation,
    User,
    UserRole,
    WorkflowCheckpoint,
    WorkflowRun,
    WorkflowStageEvent,
    WorkflowStatus,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase412WorkflowJwtSecretKey_StrongEntropy_12345"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _build_mock_gateway(steps: list[MockStep]) -> LLMGateway:
    provider = MockLLMProvider(scripted_steps=steps)
    cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    return LLMGateway(config=cfg, provider=provider)


def _triage_step() -> MockStep:
    return MockStep(
        payload=TriageModelOutput(
            category_id="C004",
            department_id="D002",
            priority=TriagePriority.P2,
            confidence=0.85,
            reasoning_summary="Water supply interruption matches D002.",
            evidence=["No municipal water supply for 3 days."],
            recommended_next_step="Assign to Water Supply field team for valve inspection.",
            uncertainty_notes=[],
        ),
        resolved_model="gemini-2.5-flash",
    )


def _rec_step() -> MockStep:
    return MockStep(
        payload=RecommendationModelOutput(
            recommended_next_action="Inspect main supply valve and restore scheduled water supply.",
            explanation="Verify valve pressure in Ward 4 and log inspection.",
            cited_chunk_ids=[],
            sop_references=[],
            supporting_evidence=[],
            facts=["Grievance is assigned to D002."],
            claims=["No water supply since morning."],
            assumptions=[],
            risks_and_limitations=["Advisory only; officer approval required."],
            confidence=0.82,
            uncertainty_note="No policy chunks ingested in test DB.",
            insufficient_evidence=True,
        ),
        resolved_model="gemini-2.5-flash",
    )


def _comm_step() -> MockStep:
    return MockStep(
        payload=CommunicationDraftModelOutput(
            draft_message="Your water supply grievance is currently being inspected by Water Supply Department.",
            verified_facts_used=["Status: ASSIGNED", "Department: D002"],
            tone_note="Neutral and informative civic update.",
        ),
        resolved_model="gemini-2.5-flash",
    )


@pytest.fixture()
def workflow_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "phase412_workflows.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "ai_provider", "mock")

    command.upgrade(_build_alembic_cfg(db_url), "head")
    engine = create_db_engine(db_url)
    SessionLocal = create_session_factory(engine)

    with SessionLocal() as db:
        ingest_datasets(db, DATASET_DIR)

        citizen = User(
            user_id="u-cit-412",
            email="citizen412@example.com",
            password_hash=hash_password("CitizenPass#123"),
            full_name="Citizen 412",
            role=UserRole.CITIZEN.value,
            is_active=True,
        )
        officer_d002 = User(
            user_id="u-off-d002",
            email="officer.d002@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Officer D002",
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
        )
        officer_d001 = User(
            user_id="u-off-d001",
            email="officer.d001@example.com",
            password_hash=hash_password("OfficerPass#123"),
            full_name="Officer D001",
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
        )
        admin_user = User(
            user_id="u-adm-412",
            email="admin412@example.com",
            password_hash=hash_password("AdminPass#123"),
            full_name="Admin 412",
            role=UserRole.ADMIN.value,
            can_handle_sensitive=False,
            is_active=True,
        )
        db.add_all([citizen, officer_d002, officer_d001, admin_user])
        db.flush()

        now = utc_now()
        g_water_id = "00000000-0000-0000-0000-000000004121"
        g_sens_id = "00000000-0000-0000-0000-000000004122"
        g_water = Grievance(
            grievance_id=g_water_id,
            citizen_user_id=citizen.user_id,
            title="Water supply disruption in Ward 4",
            complaint_text="No municipal water supply for 3 days.",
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
            policy_note="Standard 5-day SLA.",
            policy_requires_human_review=False,
            policy_auto_resolution_allowed=False,
            policy_auto_close_allowed=False,
            status=GrievanceStatus.ASSIGNED.value,
            priority="MEDIUM",
            idempotency_key=f"wf-g-{uuid.uuid4()}",
            idempotency_request_hash="a" * 64,
            sla_due_at=now + timedelta(days=5),
            created_at=now,
            updated_at=now,
        )
        g_sensitive = Grievance(
            grievance_id=g_sens_id,
            citizen_user_id=citizen.user_id,
            title="Sensitive harassment complaint",
            complaint_text="Sensitive water staff complaint.",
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
            idempotency_key=f"wf-g-{uuid.uuid4()}",
            idempotency_request_hash="b" * 64,
            sla_due_at=now + timedelta(days=3),
            created_at=now,
            updated_at=now,
        )
        db.add_all([g_water, g_sensitive])
        db.commit()

    def _override_get_db():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_orchestration_llm_gateway] = lambda: _build_mock_gateway(
        [_triage_step(), _rec_step(), _comm_step()]
    )

    try:
        with TestClient(app) as client:
            tokens = {
                "citizen": create_access_token(
                    user_id="u-cit-412",
                    role=UserRole.CITIZEN.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "officer_d002": create_access_token(
                    user_id="u-off-d002",
                    role=UserRole.OFFICER.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "officer_d001": create_access_token(
                    user_id="u-off-d001",
                    role=UserRole.OFFICER.value,
                    token_version=1,
                    secret_key=TEST_JWT_SECRET,
                )[0],
                "admin": create_access_token(
                    user_id="u-adm-412",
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
            }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_migration_0015_creates_workflow_tables(workflow_env):
    insp = inspect(workflow_env["engine"])
    tables = set(insp.get_table_names())
    assert "workflow_runs" in tables
    assert "workflow_checkpoints" in tables
    assert "workflow_stage_events" in tables


def test_full_workflow_pause_resume_and_human_gates(workflow_env):
    client: TestClient = workflow_env["client"]
    SessionLocal = workflow_env["SessionLocal"]
    off_token = workflow_env["tokens"]["officer_d002"]

    # 1. Start workflow -> runs Initialize, Triage, Duplicate, RAG, Investigation, Recommendation
    #    and MUST pause at RECOMMENDATION_REVIEW gate.
    resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers={**_auth(off_token), "Idempotency-Key": "idem-wf-1"},
    )
    assert resp.status_code == 200, resp.text
    run = resp.json()
    wf_id = run["workflow_run_id"]
    assert run["workflow_status"] == WorkflowStatus.WAITING_FOR_REVIEW.value, (
        run["workflow_status"],
        run["current_stage"],
        run["completed_stages"],
        run["pending_human_approval"],
        run["error_code"],
        run["safe_error_message"],
    )
    assert run["pending_human_approval"] == "RECOMMENDATION_REVIEW"
    assert run["grievance_resolved_by_workflow"] is False
    assert run["recommendation_id"] is not None
    assert "INITIALIZE" in run["completed_stages"]
    assert "RECOMMENDATION" in run["completed_stages"]

    # Idempotency replay returns same workflow_run_id
    replay = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers={**_auth(off_token), "Idempotency-Key": "idem-wf-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["workflow_run_id"] == wf_id

    # Duplicate active workflow without matching idempotency key is rejected (409)
    dup_resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers={**_auth(off_token), "Idempotency-Key": "idem-wf-other"},
    )
    assert dup_resp.status_code == 409

    # Trying to resume before recommendation is actually APPROVED in DB must fail with 409
    premature_resume = client.post(
        f"/api/v1/workflows/{wf_id}/resume",
        json={"action": "APPROVED"},
        headers=_auth(off_token),
    )
    assert premature_resume.status_code == 409

    # Verify durable checkpoint exists in workflow_checkpoints
    with SessionLocal() as db:
        cp_count = len(
            db.execute(
                select(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == wf_id)
            )
            .scalars()
            .all()
        )
        assert cp_count >= 1

        # Simulate officer approving recommendation in Phase 4.10
        rec = db.get(ResolutionRecommendation, run["recommendation_id"])
        assert rec is not None
        assert rec.status in {
            RecommendationStatus.DRAFT.value,
            RecommendationStatus.PENDING_REVIEW.value,
        }
        rec.status = RecommendationStatus.APPROVED.value
        rec.reviewed_by_user_id = "u-off-d002"
        rec.reviewed_at = utc_now()
        db.commit()

    # 2. Resume after recommendation approval -> drafts communication and pauses at COMMUNICATION_APPROVAL
    resumed_1 = client.post(
        f"/api/v1/workflows/{wf_id}/resume",
        json={"action": "APPROVED"},
        headers=_auth(off_token),
    )
    assert resumed_1.status_code == 200, resumed_1.text
    r1_data = resumed_1.json()
    assert r1_data["workflow_status"] == WorkflowStatus.WAITING_FOR_REVIEW.value
    assert r1_data["pending_human_approval"] == "COMMUNICATION_APPROVAL"
    assert r1_data["communication_id"] is not None

    # Verify communication is DRAFT and NOT sent, and grievance is still ASSIGNED
    with SessionLocal() as db:
        comm = db.get(CitizenCommunication, r1_data["communication_id"])
        assert comm is not None
        assert comm.status == CommunicationStatus.DRAFT.value
        assert comm.delivery_status == CommunicationDeliveryStatus.NOT_SENT.value

        grievance = db.get(Grievance, "00000000-0000-0000-0000-000000004121")
        assert grievance is not None
        assert grievance.status == GrievanceStatus.ASSIGNED.value

        # Simulate officer approving communication in Phase 4.11
        comm.status = CommunicationStatus.APPROVED.value
        comm.final_content = comm.draft_content
        comm.reviewed_by_user_id = "u-off-d002"
        comm.approved_at = utc_now()
        db.commit()

    # 3. Resume after communication approval -> completes with warnings (empty KB in test)
    resumed_2 = client.post(
        f"/api/v1/workflows/{wf_id}/resume",
        json={"action": "APPROVED"},
        headers=_auth(off_token),
    )
    assert resumed_2.status_code == 200, resumed_2.text
    r2_data = resumed_2.json()
    assert r2_data["workflow_status"] in {
        WorkflowStatus.COMPLETED.value,
        WorkflowStatus.COMPLETED_WITH_WARNINGS.value,
    }
    assert r2_data["pending_human_approval"] is None
    assert r2_data["grievance_resolved_by_workflow"] is False

    # Verify grievance was NEVER closed/rejected and communication was NEVER auto-sent
    with SessionLocal() as db:
        grievance = db.get(Grievance, "00000000-0000-0000-0000-000000004121")
        assert grievance is not None
        assert grievance.status == GrievanceStatus.ASSIGNED.value

        comm = db.get(CitizenCommunication, r1_data["communication_id"])
        assert comm is not None
        assert comm.delivery_status == CommunicationDeliveryStatus.NOT_SENT.value

        audit_actions = set(
            db.execute(
                select(AuditLog.action).where(AuditLog.resource_id == wf_id)
            )
            .scalars()
            .all()
        )
        assert "WORKFLOW_ORCHESTRATION_STARTED" in audit_actions
        assert "WORKFLOW_ORCHESTRATION_PAUSED" in audit_actions
        assert "WORKFLOW_ORCHESTRATION_RESUMED" in audit_actions
        assert "WORKFLOW_ORCHESTRATION_COMPLETED" in audit_actions

    # 4. Safe execution history endpoint
    hist_resp = client.get(f"/api/v1/workflows/{wf_id}/history", headers=_auth(off_token))
    assert hist_resp.status_code == 200
    events = hist_resp.json()["events"]
    assert len(events) >= 6


def test_workflow_rbac_department_and_sensitive_isolation(workflow_env):
    client: TestClient = workflow_env["client"]
    tokens = workflow_env["tokens"]

    # Citizen cannot start workflow
    cit_resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers=_auth(tokens["citizen"]),
    )
    assert cit_resp.status_code == 403

    # Cross-department officer (D001) cannot start workflow for D002 grievance
    cross_resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers=_auth(tokens["officer_d001"]),
    )
    assert cross_resp.status_code == 403

    # Officer without sensitive clearance cannot start workflow for sensitive grievance
    sens_resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004122/workflow",
        json={"language": "en"},
        headers=_auth(tokens["officer_d002"]),
    )
    assert sens_resp.status_code == 403

    # Officer D002 starts workflow; D001 cannot view or resume it
    started = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers=_auth(tokens["officer_d002"]),
    )
    assert started.status_code == 200
    wf_id = started.json()["workflow_run_id"]

    assert (
        client.get(f"/api/v1/workflows/{wf_id}", headers=_auth(tokens["officer_d001"])).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/workflows/{wf_id}/resume",
            json={"action": "APPROVED"},
            headers=_auth(tokens["officer_d001"]),
        ).status_code
        == 403
    )


def test_workflow_bounded_retry_and_cancel(workflow_env, monkeypatch: pytest.MonkeyPatch):
    client: TestClient = workflow_env["client"]
    admin_token = workflow_env["tokens"]["admin"]

    import app.agents.orchestration.nodes as orch_nodes

    real_detect = orch_nodes.detect_duplicates_for_grievance
    calls = {"n": 0}

    def _flaky_detect(db, *, user, grievance_id, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("Simulated transient duplicate scan timeout")
        return real_detect(db, user=user, grievance_id=grievance_id, **kwargs)

    monkeypatch.setattr(orch_nodes, "detect_duplicates_for_grievance", _flaky_detect)
    app.dependency_overrides[get_orchestration_llm_gateway] = lambda: _build_mock_gateway(
        [
            _triage_step(),
            _rec_step(),
        ]
    )

    resp = client.post(
        "/api/v1/grievances/00000000-0000-0000-0000-000000004121/workflow",
        json={"language": "en"},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 200, resp.text
    run = resp.json()
    assert run["workflow_status"] == WorkflowStatus.WAITING_FOR_REVIEW.value
    assert run["retry_count"] >= 1

    # Cancel active waiting workflow
    cancel_resp = client.post(
        f"/api/v1/workflows/{run['workflow_run_id']}/cancel",
        json={"reason": "Officer superseded case"},
        headers=_auth(admin_token),
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["workflow_status"] == WorkflowStatus.CANCELLED.value

    # Cannot resume a cancelled workflow
    resume_cancelled = client.post(
        f"/api/v1/workflows/{run['workflow_run_id']}/resume",
        json={"action": "APPROVED"},
        headers=_auth(admin_token),
    )
    assert resume_cancelled.status_code == 409


def test_workflow_survives_process_restart_and_continues_from_interrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Verify DatabaseCheckpointSaver survives full Python process restarts across interrupts."""
    db_file = tmp_path / "restart_checkpoint.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)

    command.upgrade(_build_alembic_cfg(db_url), "head")
    engine = create_db_engine(db_url)
    SessionLocal = create_session_factory(engine)
    g_id = "00000000-0000-0000-0000-000000004129"
    with SessionLocal() as db:
        ingest_datasets(db, DATASET_DIR)
        now = utc_now()
        db.add(
            User(
                user_id="u-cit-restart",
                email="cit.restart@example.com",
                password_hash=hash_password("CitizenPass#123"),
                full_name="Citizen Restart",
                role=UserRole.CITIZEN.value,
                is_active=True,
            )
        )
        db.add(
            User(
                user_id="u-off-restart",
                email="off.restart@example.com",
                password_hash=hash_password("OfficerPass#123"),
                full_name="Officer Restart",
                role=UserRole.OFFICER.value,
                department_id="D002",
                can_handle_sensitive=False,
                is_active=True,
            )
        )
        db.flush()
        db.add(
            Grievance(
                grievance_id=g_id,
                citizen_user_id="u-cit-restart",
                title="Restart persistence check",
                complaint_text="Water pipe leak in Ward 4.",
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
                policy_note="Standard 5-day SLA.",
                policy_requires_human_review=False,
                policy_auto_resolution_allowed=False,
                policy_auto_close_allowed=False,
                status=GrievanceStatus.ASSIGNED.value,
                priority="MEDIUM",
                idempotency_key=f"wf-restart-{uuid.uuid4()}",
                idempotency_request_hash="c" * 64,
                sla_due_at=now + timedelta(days=5),
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()
    engine.dispose()

    helper_preamble = f"""
import json
from app.config import settings
settings.database_url = {db_url!r}
settings.jwt_secret_key = {TEST_JWT_SECRET!r}
settings.ai_provider = 'mock'
from app.db.session import create_db_engine, create_session_factory
from app.db.types import utc_now
from app.models import User, ResolutionRecommendation, RecommendationStatus, CitizenCommunication, CommunicationStatus
from app.ai import AIConfig, AIProviderName, LLMGateway, MockLLMProvider, MockStep
from app.ai.recommendation_contracts import RecommendationModelOutput
from app.ai.communication_contracts import CommunicationDraftModelOutput
from app.agents.orchestration.service import start_grievance_workflow, resume_workflow
from app.schemas.workflow import StartWorkflowRequest, ResumeWorkflowRequest

def make_gw(steps):
    cfg = AIConfig(provider=AIProviderName.MOCK, default_model='gemini-2.5-flash', approved_models=('gemini-2.5-flash',), max_retries=0)
    return LLMGateway(config=cfg, provider=MockLLMProvider(scripted_steps=steps))

rec_step = MockStep(payload=RecommendationModelOutput(
    recommended_next_action='Inspect main supply valve.',
    explanation='Verify valve pressure in Ward 4.',
    cited_chunk_ids=[], sop_references=[], supporting_evidence=[],
    facts=['Grievance assigned to D002.'], claims=['Water pipe leak.'],
    assumptions=[], risks_and_limitations=['Advisory only.'],
    confidence=0.82, uncertainty_note='No chunks.', insufficient_evidence=True,
), resolved_model='gemini-2.5-flash')

comm_step = MockStep(payload=CommunicationDraftModelOutput(
    draft_message='Your water supply grievance is under inspection by Water Supply Department.',
    verified_facts_used=['Status: ASSIGNED'],
    tone_note='Neutral civic update.',
), resolved_model='gemini-2.5-flash')

eng = create_db_engine({db_url!r})
SF = create_session_factory(eng)
"""

    # Subprocess 1: start workflow and exit at RECOMMENDATION_REVIEW interrupt
    p1_code = helper_preamble + f"""
with SF() as db:
    u = db.get(User, 'u-off-restart')
    res = start_grievance_workflow(db, user=u, grievance_id={g_id!r}, payload=StartWorkflowRequest(language='en'), llm_gateway=make_gw([rec_step]))
    print(json.dumps({{'wf_id': res.workflow_run_id, 'status': res.workflow_status, 'gate': res.pending_human_approval, 'rec_id': res.recommendation_id}}))
"""
    p1 = subprocess.run([sys.executable, "-c", p1_code], cwd=str(BACKEND_DIR), capture_output=True, text=True, check=True)
    out1 = [line for line in p1.stdout.strip().splitlines() if line.startswith("{")][-1]
    import json
    d1 = json.loads(out1)
    assert d1["status"] == WorkflowStatus.WAITING_FOR_REVIEW.value
    assert d1["gate"] == "RECOMMENDATION_REVIEW"
    wf_id = d1["wf_id"]

    # Subprocess 2 (fresh OS process): approve recommendation and resume -> pauses at COMMUNICATION_APPROVAL
    p2_code = helper_preamble + f"""
with SF() as db:
    rec = db.get(ResolutionRecommendation, {d1['rec_id']!r})
    rec.status = RecommendationStatus.APPROVED.value
    rec.reviewed_by_user_id = 'u-off-restart'
    rec.reviewed_at = utc_now()
    db.commit()
    u = db.get(User, 'u-off-restart')
    res = resume_workflow(db, user=u, workflow_run_id={wf_id!r}, payload=ResumeWorkflowRequest(action='APPROVED'), llm_gateway=make_gw([comm_step]))
    print(json.dumps({{'status': res.workflow_status, 'gate': res.pending_human_approval, 'comm_id': res.communication_id}}))
"""
    p2 = subprocess.run([sys.executable, "-c", p2_code], cwd=str(BACKEND_DIR), capture_output=True, text=True, check=True)
    out2 = [line for line in p2.stdout.strip().splitlines() if line.startswith("{")][-1]
    d2 = json.loads(out2)
    assert d2["status"] == WorkflowStatus.WAITING_FOR_REVIEW.value
    assert d2["gate"] == "COMMUNICATION_APPROVAL"

    # Subprocess 3 (fresh OS process): approve communication and resume -> completes cleanly
    p3_code = helper_preamble + f"""
with SF() as db:
    comm = db.get(CitizenCommunication, {d2['comm_id']!r})
    comm.status = CommunicationStatus.APPROVED.value
    comm.final_content = comm.draft_content
    comm.reviewed_by_user_id = 'u-off-restart'
    comm.approved_at = utc_now()
    db.commit()
    u = db.get(User, 'u-off-restart')
    res = resume_workflow(db, user=u, workflow_run_id={wf_id!r}, payload=ResumeWorkflowRequest(action='APPROVED'), llm_gateway=make_gw([]))
    print(json.dumps({{'status': res.workflow_status, 'gate': res.pending_human_approval, 'resolved': res.grievance_resolved_by_workflow}}))
"""
    p3 = subprocess.run([sys.executable, "-c", p3_code], cwd=str(BACKEND_DIR), capture_output=True, text=True, check=True)
    out3 = [line for line in p3.stdout.strip().splitlines() if line.startswith("{")][-1]
    d3 = json.loads(out3)
    assert d3["status"] in {WorkflowStatus.COMPLETED.value, WorkflowStatus.COMPLETED_WITH_WARNINGS.value}
    assert d3["gate"] is None
    assert d3["resolved"] is False

    # Verify prior stages were NOT re-executed across process restarts
    verify_engine = create_db_engine(db_url)
    VerifySF = create_session_factory(verify_engine)
    with VerifySF() as db:
        events = list(
            db.execute(
                select(WorkflowStageEvent).where(WorkflowStageEvent.workflow_run_id == wf_id)
            )
            .scalars()
            .all()
        )
        stage_names = [e.stage_name for e in events]
        assert stage_names.count("INITIALIZE") == 1
        assert stage_names.count("DUPLICATE_DETECTION") == 1
        assert stage_names.count("KNOWLEDGE_RETRIEVAL") == 1
        assert stage_names.count("INVESTIGATION_CONTEXT") == 1
        assert (
            len(
                [
                    e
                    for e in events
                    if e.stage_name == "RECOMMENDATION" and e.stage_status == "COMPLETED"
                ]
            )
            == 1
        )
        assert (
            len(
                [
                    e
                    for e in events
                    if e.stage_name == "COMMUNICATION_DRAFT" and e.stage_status == "COMPLETED"
                ]
            )
            == 1
        )
        assert stage_names.count("COMPLETION") == 1
    verify_engine.dispose()
