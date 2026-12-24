"""Phase 4.11 tests: Citizen Communication Intelligence, multilingual fallback, RBAC, delivery & privacy."""

from datetime import timedelta
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select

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
    GrievanceStatusHistory,
    RecommendationStatus,
    ResolutionRecommendation,
    User,
    UserRole,
)
from app.services.communication_delivery import (
    CommunicationDeliveryProvider,
    DeliveryResult,
    get_communication_delivery_provider,
)
from app.services.communication_service import get_communication_llm_gateway

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "data" / "synthetic"
TEST_JWT_SECRET = "Phase411CommJwtSecretKey_StrongEntropy_123456"


def _build_alembic_cfg(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _build_mock_gateway(
    steps: list[MockStep],
    *,
    capture_prompts: list[str] | None = None,
) -> LLMGateway:
    class _CapturingMock(MockLLMProvider):
        def generate_structured(self, request, **kwargs):
            if capture_prompts is not None:
                capture_prompts.append(request.user_content)
            return super().generate_structured(request, **kwargs)

    cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    return LLMGateway(config=cfg, provider=_CapturingMock(scripted_steps=steps))


@pytest.fixture()
def comm_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "phase411_comm.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "database_url", db_url)
    monkeypatch.setattr(settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    monkeypatch.setattr(settings, "communication_delivery_provider", "mock")

    command.upgrade(_build_alembic_cfg(db_url), "head")

    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        ingest_datasets(db, dataset_dir=DATASET_DIR)
        db.commit()

    def _override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield client, session_factory

    app.dependency_overrides.clear()
    engine.dispose()


def _seed_comm_fixtures(sf) -> dict[str, str]:
    pw = hash_password("StrongCommPass!123")
    now = utc_now()
    with sf() as db:
        admin = User(
            user_id=str(uuid.uuid4()),
            email="admin.comm@nanded.demo.invalid",
            full_name="Comm Admin",
            password_hash=pw,
            role=UserRole.ADMIN.value,
            is_active=True,
            token_version=1,
        )
        water_officer = User(
            user_id=str(uuid.uuid4()),
            email="officer.water.comm@nanded.demo.invalid",
            full_name="Water Officer",
            password_hash=pw,
            role=UserRole.OFFICER.value,
            department_id="D002",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        pwd_officer = User(
            user_id=str(uuid.uuid4()),
            email="officer.pwd.comm@nanded.demo.invalid",
            full_name="PWD Officer",
            password_hash=pw,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        citizen_owner = User(
            user_id=str(uuid.uuid4()),
            email="citizen.owner@nanded.demo.invalid",
            full_name="Citizen Owner",
            password_hash=pw,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        citizen_other = User(
            user_id=str(uuid.uuid4()),
            email="citizen.other@nanded.demo.invalid",
            full_name="Citizen Other",
            password_hash=pw,
            role=UserRole.CITIZEN.value,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin, water_officer, pwd_officer, citizen_owner, citizen_other])
        db.flush()

        g = Grievance(
            grievance_id=str(uuid.uuid4()),
            citizen_user_id=citizen_owner.user_id,
            title="Irregular drinking water supply",
            complaint_text="Low water pressure in Ward 4.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="Ward 4",
            citizen_confirmed=True,
            category_id="C004",
            department_id="D002",
            policy_category="Water Supply",
            policy_subcategory="Irregular Drinking Water Supply",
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
            idempotency_key=f"comm-g-{uuid.uuid4()}",
            idempotency_request_hash="a" * 64,
            sla_due_at=now + timedelta(days=5),
            created_at=now,
            updated_at=now,
        )
        db.add(g)
        db.flush()

        # Add internal note (must NEVER leak!) + citizen-visible summary
        db.add(
            GrievanceStatusHistory(
                history_id=str(uuid.uuid4()),
                grievance_id=g.grievance_id,
                from_status=GrievanceStatus.SUBMITTED.value,
                to_status=GrievanceStatus.ASSIGNED.value,
                actor_type="ADMIN",
                actor_user_id=admin.user_id,
                citizen_summary="Assigned to Water Supply Department.",
                internal_note="SECRET_INTERNAL_OFFICER_NOTE_DO_NOT_LEAK_9876543210",
                created_at=now,
            )
        )

        # Add ONE unapproved (DRAFT) and ONE APPROVED recommendation
        db.add_all(
            [
                ResolutionRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    grievance_id=g.grievance_id,
                    requested_by_user_id=water_officer.user_id,
                    status=RecommendationStatus.DRAFT.value,
                    advisory_only=True,
                    retrieval_mode="KEYWORD_ONLY_PGVECTOR_UNAVAILABLE",
                    insufficient_evidence=False,
                    conflicting_evidence=False,
                    invalid_citations_rejected=0,
                    confidence=0.6,
                    recommended_next_action="UNAPPROVED_DRAFT_ACTION_NEVER_LEAK",
                    explanation="Unapproved draft",
                    uncertainty_note="Draft",
                    sop_references_json=[],
                    retrieved_evidence_json=[],
                    cited_chunk_ids_json=[],
                    supporting_evidence_json=[],
                    evidence_gaps_json={},
                    facts_json=[],
                    claims_json=[],
                    assumptions_json=[],
                    risks_json=[],
                    alternative_actions_json=[],
                    created_at=now,
                    updated_at=now,
                ),
                ResolutionRecommendation(
                    recommendation_id=str(uuid.uuid4()),
                    grievance_id=g.grievance_id,
                    requested_by_user_id=water_officer.user_id,
                    status=RecommendationStatus.APPROVED.value,
                    advisory_only=True,
                    retrieval_mode="KEYWORD_ONLY_PGVECTOR_UNAVAILABLE",
                    insufficient_evidence=False,
                    conflicting_evidence=False,
                    invalid_citations_rejected=0,
                    confidence=0.85,
                    recommended_next_action="APPROVED_VALVE_INSPECTION_STEP",
                    explanation="Approved advisory",
                    uncertainty_note="Verify on site",
                    sop_references_json=[],
                    retrieved_evidence_json=[],
                    cited_chunk_ids_json=[],
                    supporting_evidence_json=[],
                    evidence_gaps_json={},
                    facts_json=[],
                    claims_json=[],
                    assumptions_json=[],
                    risks_json=[],
                    alternative_actions_json=[],
                    reviewed_by_user_id=admin.user_id,
                    reviewed_at=now,
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        db.commit()

        return {
            "admin_token": create_access_token(
                user_id=admin.user_id, role=UserRole.ADMIN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "water_token": create_access_token(
                user_id=water_officer.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "pwd_token": create_access_token(
                user_id=pwd_officer.user_id, role=UserRole.OFFICER.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "owner_token": create_access_token(
                user_id=citizen_owner.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "other_token": create_access_token(
                user_id=citizen_other.user_id, role=UserRole.CITIZEN.value, token_version=1, secret_key=TEST_JWT_SECRET
            )[0],
            "grievance_id": g.grievance_id,
        }


def test_migration_0014_sqlite_upgrade_downgrade_and_orm_match(tmp_path: Path) -> None:
    db_path = tmp_path / "mig0014.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = _build_alembic_cfg(db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    try:
        cols = {c["name"] for c in inspect(engine).get_columns("citizen_communications")}
        assert cols == set(CitizenCommunication.__table__.columns.keys())
    finally:
        engine.dispose()

    command.downgrade(cfg, "0013_phase49_recommendations")
    engine = create_db_engine(db_url)
    try:
        assert "citizen_communications" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    try:
        assert "citizen_communications" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_full_communication_lifecycle_privacy_edit_review_send_and_citizen_view(comm_env) -> None:
    client, sf = comm_env
    data = _seed_comm_fixtures(sf)
    water_hdr = {"Authorization": f"Bearer {data['water_token']}"}
    admin_hdr = {"Authorization": f"Bearer {data['admin_token']}"}
    owner_hdr = {"Authorization": f"Bearer {data['owner_token']}"}

    captured: list[str] = []
    gw = _build_mock_gateway(
        [
            MockStep(
                payload=CommunicationDraftModelOutput(
                    draft_message="आपली तक्रार पाणी पुरवठा विभागाकडे प्रक्रियेत आहे (मंजूर तपासणी टप्पा).",
                    verified_facts_used=["Status is ASSIGNED"],
                    tone_note="Polite Marathi update.",
                )
            )
        ],
        capture_prompts=captured,
    )
    app.dependency_overrides[get_communication_llm_gateway] = lambda: gw

    # 1. Generate Marathi draft
    r_gen = client.post(
        f"/api/v1/grievances/{data['grievance_id']}/communications",
        headers=water_hdr,
        json={"communication_type": "STATUS_UPDATE", "language": "mr", "submit_for_review": False},
    )
    assert r_gen.status_code == 201, r_gen.text
    comm_id = r_gen.json()["communication_id"]
    assert r_gen.json()["status"] == "DRAFT"
    assert r_gen.json()["language"] == "mr"
    assert r_gen.json()["final_content"] is None

    # Context MUST exclude internal notes and unapproved DRAFT recommendations, while keeping APPROVED rec
    assert len(captured) == 1
    assert "SECRET_INTERNAL_OFFICER_NOTE_DO_NOT_LEAK" not in captured[0]
    assert "UNAPPROVED_DRAFT_ACTION_NEVER_LEAK" not in captured[0]
    assert "APPROVED_VALVE_INSPECTION_STEP" in captured[0]

    # Citizen CANNOT see DRAFT communication yet
    r_cit_empty = client.get(
        f"/api/v1/citizen/grievances/{data['grievance_id']}/communications",
        headers=owner_hdr,
    )
    assert r_cit_empty.status_code == 200
    assert r_cit_empty.json()["items"] == []

    # 2. Edit draft
    r_edit = client.patch(
        f"/api/v1/communications/{comm_id}",
        headers=water_hdr,
        json={"draft_content": "सुधारित अद्यतन: आपली पाणी पुरवठा तक्रार तपासणीसाठी नेमली आहे."},
    )
    assert r_edit.status_code == 200
    assert "सुधारित अद्यतन" in r_edit.json()["draft_content"]

    # Invalid direct review from DRAFT -> 409
    assert (
        client.post(
            f"/api/v1/communications/{comm_id}/review",
            headers=admin_hdr,
            json={"decision": "APPROVED"},
        ).status_code
        == 409
    )

    # 3. Submit -> Request Revision -> Edit -> Resubmit -> Approve
    assert (
        client.post(f"/api/v1/communications/{comm_id}/submit", headers=water_hdr, json={}).json()[
            "status"
        ]
        == "PENDING_REVIEW"
    )
    # NEEDS_REVISION requires comment (422)
    assert (
        client.post(
            f"/api/v1/communications/{comm_id}/review",
            headers=admin_hdr,
            json={"decision": "NEEDS_REVISION"},
        ).status_code
        == 422
    )
    r_rev = client.post(
        f"/api/v1/communications/{comm_id}/review",
        headers=admin_hdr,
        json={"decision": "NEEDS_REVISION", "review_comment": "Add department name clearly."},
    )
    assert r_rev.status_code == 200 and r_rev.json()["status"] == "NEEDS_REVISION"

    # Cannot send while NEEDS_REVISION (409)
    assert client.post(f"/api/v1/communications/{comm_id}/send", headers=water_hdr).status_code == 409

    assert (
        client.patch(
            f"/api/v1/communications/{comm_id}",
            headers=water_hdr,
            json={"draft_content": "पाणी पुरवठा विभाग: आपली तक्रार तपासणीसाठी प्रक्रियेत आहे."},
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/communications/{comm_id}/submit", headers=water_hdr, json={}).status_code == 200
    r_app = client.post(
        f"/api/v1/communications/{comm_id}/review",
        headers=admin_hdr,
        json={"decision": "APPROVED", "review_comment": "Approved Marathi update."},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "APPROVED"
    assert "पाणी पुरवठा विभाग" in r_app.json()["final_content"]

    # Cannot edit after approval (409)
    assert (
        client.patch(
            f"/api/v1/communications/{comm_id}",
            headers=water_hdr,
            json={"draft_content": "Attempted post-approval edit should fail."},
        ).status_code
        == 409
    )

    # 4. Send via Mock delivery provider -> SENT + MOCK_DELIVERED
    r_send = client.post(f"/api/v1/communications/{comm_id}/send", headers=water_hdr)
    assert r_send.status_code == 200
    assert r_send.json()["status"] == "SENT"
    assert r_send.json()["delivery_status"] == "MOCK_DELIVERED"
    assert r_send.json()["delivery_provider"] == "mock"
    assert r_send.json()["delivered_at"] is not None

    # 5. Citizen owner sees ONLY sanitized public fields (no review_comment, no draft_content, no source_context)
    r_cit = client.get(
        f"/api/v1/citizen/grievances/{data['grievance_id']}/communications",
        headers=owner_hdr,
    )
    assert r_cit.status_code == 200
    cit_items = r_cit.json()["items"]
    assert len(cit_items) == 1
    pub = cit_items[0]
    assert pub["language"] == "mr"
    assert pub["status"] == "SENT"
    assert "पाणी पुरवठा विभाग" in pub["message_content"]
    assert "review_comment" not in pub
    assert "source_context" not in pub
    assert "draft_content" not in pub

    # Verify audit events persisted
    with sf() as db:
        actions = set(
            db.scalars(
                select(AuditLog.action).where(AuditLog.resource_id == data["grievance_id"])
            ).all()
        )
        assert {
            "AI_COMMUNICATION_GENERATED",
            "COMMUNICATION_DRAFT_EDITED",
            "COMMUNICATION_SUBMITTED",
            "COMMUNICATION_REVIEWED",
            "COMMUNICATION_SEND_ATTEMPTED",
        }.issubset(actions)


@pytest.mark.parametrize("lang", ["en", "hi", "mr"])
def test_multilingual_deterministic_fallback_when_gateway_fails(comm_env, lang: str) -> None:
    client, sf = comm_env
    data = _seed_comm_fixtures(sf)
    gw = _build_mock_gateway(
        [
            MockStep(
                exception=AIGatewayError(
                    code=AIErrorCode.RATE_LIMITED,
                    message="Quota exceeded",
                    provider="mock",
                    retryable=False,
                )
            )
        ]
    )
    app.dependency_overrides[get_communication_llm_gateway] = lambda: gw

    r = client.post(
        f"/api/v1/grievances/{data['grievance_id']}/communications",
        headers={"Authorization": f"Bearer {data['water_token']}"},
        json={"communication_type": "STATUS_UPDATE", "language": lang},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["fallback_used"] is True
    assert body["language"] == lang
    assert data["grievance_id"] in body["draft_content"]
    assert "SECRET_INTERNAL_OFFICER_NOTE" not in body["draft_content"]


def test_delivery_failure_and_rbac_ownership_enforcement(comm_env) -> None:
    client, sf = comm_env
    data = _seed_comm_fixtures(sf)
    water_hdr = {"Authorization": f"Bearer {data['water_token']}"}
    admin_hdr = {"Authorization": f"Bearer {data['admin_token']}"}

    class _FailingDeliveryProvider(CommunicationDeliveryProvider):
        provider_name = "mock"

        def send_message(self, **_kwargs) -> DeliveryResult:
            return DeliveryResult(
                success=False,
                delivery_status=CommunicationDeliveryStatus.FAILED,
                provider_name=self.provider_name,
                error_sanitized="Simulated gateway timeout AIzaSyFakeSecretMustRedact",
            )

    gw = _build_mock_gateway(
        [
            MockStep(
                payload=CommunicationDraftModelOutput(
                    draft_message="Your grievance is currently assigned to Water Supply Department.",
                    verified_facts_used=["Assigned"],
                    tone_note="Clear update.",
                )
            )
        ]
    )
    app.dependency_overrides[get_communication_llm_gateway] = lambda: gw
    app.dependency_overrides[get_communication_delivery_provider] = lambda: _FailingDeliveryProvider()

    r_gen = client.post(
        f"/api/v1/grievances/{data['grievance_id']}/communications",
        headers=water_hdr,
        json={"language": "en", "submit_for_review": True},
    )
    comm_id = r_gen.json()["communication_id"]
    assert (
        client.post(
            f"/api/v1/communications/{comm_id}/review",
            headers=admin_hdr,
            json={"decision": "APPROVED"},
        ).status_code
        == 200
    )

    r_fail = client.post(f"/api/v1/communications/{comm_id}/send", headers=water_hdr)
    assert r_fail.status_code == 200
    assert r_fail.json()["status"] == "FAILED"
    assert r_fail.json()["delivery_status"] == "FAILED"
    assert "AIza" not in (r_fail.json()["delivery_error_sanitized"] or "")

    # Cross-department officer blocked (403)
    assert (
        client.get(
            f"/api/v1/grievances/{data['grievance_id']}/communications",
            headers={"Authorization": f"Bearer {data['pwd_token']}"},
        ).status_code
        == 403
    )

    # Non-owner citizen blocked (403)
    assert (
        client.get(
            f"/api/v1/citizen/grievances/{data['grievance_id']}/communications",
            headers={"Authorization": f"Bearer {data['other_token']}"},
        ).status_code
        == 403
    )

    # Citizen blocked from officer endpoints (403)
    assert (
        client.post(
            f"/api/v1/communications/{comm_id}/review",
            headers={"Authorization": f"Bearer {data['owner_token']}"},
            json={"decision": "APPROVED"},
        ).status_code
        == 403
    )
