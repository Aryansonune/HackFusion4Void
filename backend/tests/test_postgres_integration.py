"""Opt-in live PostgreSQL integration tests against dedicated grievance_test database.

Scope (Increment B): Fixtures + integration tests 1-10.
Requires PG_TEST_MIGRATOR_URL and PG_TEST_RUNTIME_URL pointing to
127.0.0.1:55432/grievance_test with distinct non-superuser roles.
"""

from collections.abc import Callable, Iterator
from datetime import timedelta
import json
import threading
import time
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
import pytest
from sqlalchemy import Engine, create_engine, func, select, text, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DBAPIError, IntegrityError, InternalError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.ai import (
    AI_GATEWAY_EXECUTED_ACTION,
    AIAuthError,
    AIConfig,
    AIErrorCode,
    AIExecutionOutcome,
    AIProviderName,
    AIProviderUnavailableError,
    AIRequest,
    AgentExecutionMetadata,
    LLMGateway,
    MockLLMProvider,
    MockStep,
    RedactionMode,
    UnapprovedModelError,
    add_gateway_success_audit,
    record_gateway_failure_audit,
    redact_grievance_text,
)
from app.api.deps import dispose_cached_engines, get_db
from app.config import settings
from app.core.correlation import _correlation_id_ctx
from app.core.rate_limit import reset_rate_limiters
from app.core.security import hash_password
from app.db.session import create_session_factory
from app.db.types import utc_now
from app.main import app
from app.ai.intake_contracts import IntakeModelExtractionOutput
from app.models import (
    AuditAction,
    AuditActorType,
    AuditAgentName,
    AuditLog,
    AuditOutcome,
    AuditResourceType,
    AuditRetentionClass,
    DepartmentDirectory,
    Grievance,
    GrievanceAssignment,
    GrievanceCategoryMaster,
    GrievanceLanguage,
    GrievanceStatus,
    GrievanceStatusHistory,
    HistoryActorType,
    IntakeDraft,
    IntakeDraftStatus,
    IntakeTurn,
    IntakeUrgencyLevel,
    MockGrievanceHistory,
    ResolutionActor,
    User,
    UserRole,
)
from app.models.grievance_assignment import AssignmentActorType, AssignmentEndedReason
from app.schemas.auth import AdminUpdateUserRequest
from app.schemas.grievance import GrievanceCreateRequest
from app.schemas.intake import (
    IntakeConfirmSubmitRequest,
    IntakeDraftCreateTextRequest,
    IntakeDraftPatchRequest,
)
from app.schemas.lifecycle import (
    AdminAdjudicateAction,
    AdminAdjudicateRequest,
    AdminAssignGrievanceRequest,
    CitizenConfirmResolutionRequest,
    CitizenDisputeRequest,
    OfficerTransitionAction,
    OfficerTransitionRequest,
)
from app.services import auth_service as auth_service_mod
from app.services import grievance_service as grievance_service_mod
from app.services import intake_service as intake_service_mod
from app.services import lifecycle_service as lifecycle_service_mod
from app.services.audit_service import add_success_audit
from app.services.auth_service import (
    admin_update_user,
    bootstrap_admin_user,
    change_user_password,
)
from app.services.grievance_service import submit_grievance
from app.services.intake_service import (
    confirm_and_submit_intake_draft,
    create_text_intake_draft,
    patch_citizen_intake_draft,
)
from app.services.lifecycle_service import (
    _lock_active_assignments,
    _lock_grievance,
    _lock_users,
    admin_adjudicate_grievance,
    admin_assign_grievance,
    citizen_confirm_resolution,
    citizen_dispute_grievance,
    get_officer_assigned_grievance_detail,
    officer_transition_grievance,
)
from tests.pg_test_guards import (
    ALLOWED_PG_TEST_DATABASE,
    ALLOWED_PG_TEST_PORT,
    PG_TEST_ADVISORY_LOCK_KEY,
    PgTestConfigError,
    ValidatedPgTestConfig,
    reject_parallel_xdist,
    resolve_pg_test_urls,
    run_failure_safe_cleanup,
)

pytestmark = pytest.mark.postgres

_PG_CONNECT_ARGS = {
    "connect_timeout": 5,
    "options": "-c lock_timeout=5000 -c statement_timeout=10000",
}

_EXPECTED_ALEMBIC_HEAD = "0016_phase413_automation"
_EXPECTED_PUBLIC_TABLES = frozenset(
    {
        "alembic_version",
        "audit_logs",
        "automation_action_proposals",
        "automation_execution_events",
        "automation_tasks",
        "citizen_communications",
        "department_directory",
        "duplicate_group_members",
        "duplicate_groups",
        "grievance_assignments",
        "grievance_category_master",
        "grievance_status_history",
        "grievance_triage_recommendations",
        "grievances",
        "intake_drafts",
        "intake_turns",
        "knowledge_chunks",
        "knowledge_documents",
        "mock_grievance_history",
        "resolution_recommendations",
        "sla_escalations",
        "users",
        "workflow_checkpoints",
        "workflow_runs",
        "workflow_stage_events",
    }
)


class _PgReportPlugin:
    """Capture per-test call reports and module call failures without needing conftest.py."""

    def __init__(self, module_obj: object) -> None:
        self._module_obj = module_obj
        self.call_failures = 0

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item: pytest.Item, call: pytest.CallInfo[object]):
        outcome = yield
        rep = outcome.get_result()
        setattr(item, f"rep_{rep.when}", rep)
        if getattr(item, "module", None) is self._module_obj and rep.when == "call" and rep.failed:
            self.call_failures += 1


def _sqlstate(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    return getattr(orig, "sqlstate", None)


def _truncate_operational_tables(migrator_engine: Engine) -> None:
    """Truncate operational Phase 3 tables in dependency order without CASCADE."""
    with migrator_engine.begin() as conn:
        db_name = conn.execute(text("SELECT current_database()")).scalar_one()
        is_super = conn.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar_one()
        if db_name != ALLOWED_PG_TEST_DATABASE or is_super:
            raise RuntimeError(
                f"Refusing TRUNCATE on unexpected DB={db_name!r} is_super={is_super!r}."
            )
        conn.execute(
            text(
                "TRUNCATE TABLE "
                "public.citizen_communications, "
                "public.resolution_recommendations, "
                "public.sla_escalations, "
                "public.duplicate_group_members, "
                "public.duplicate_groups, "
                "public.knowledge_chunks, "
                "public.knowledge_documents, "
                "public.grievance_triage_recommendations, "
                "public.intake_turns, "
                "public.intake_drafts, "
                "public.audit_logs, "
                "public.grievance_status_history, "
                "public.grievance_assignments, "
                "public.grievances, "
                "public.users "
                "RESTART IDENTITY"
            )
        )


def _verify_live_preflight(
    lock_conn,
    runtime_engine: Engine,
    cfg: ValidatedPgTestConfig,
) -> dict[str, object]:
    """Run read-only live database identity, role, schema, and catalog checks."""
    mig_row = (
        lock_conn.execute(
            text(
                """
                SELECT
                    current_database() AS db_name,
                    current_user AS role_name,
                    inet_server_port() AS server_port,
                    r.rolsuper AS is_super,
                    r.rolbypassrls AS bypass_rls,
                    pg_catalog.pg_get_userbyid(n.nspowner) AS public_owner
                FROM pg_roles r
                CROSS JOIN pg_namespace n
                WHERE r.rolname = current_user AND n.nspname = 'public'
                """
            )
        )
        .mappings()
        .one()
    )
    if (
        mig_row["db_name"] != ALLOWED_PG_TEST_DATABASE
        or mig_row["server_port"] != ALLOWED_PG_TEST_PORT
        or mig_row["role_name"] != cfg.migrator_user
        or mig_row["public_owner"] != cfg.migrator_user
        or mig_row["role_name"].lower() == "postgres"
        or mig_row["is_super"]
        or mig_row["bypass_rls"]
    ):
        raise RuntimeError(f"Unsafe migrator live identity check: {dict(mig_row)}")

    tables = set(
        lock_conn.execute(
            text(
                """
                SELECT c.relname
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
                """
            )
        )
        .scalars()
        .all()
    )
    if tables != _EXPECTED_PUBLIC_TABLES:
        raise RuntimeError(
            f"Unexpected public tables on {ALLOWED_PG_TEST_DATABASE}: {sorted(tables)}"
        )

    heads = list(
        lock_conn.execute(text("SELECT version_num FROM public.alembic_version"))
        .scalars()
        .all()
    )
    if heads != [_EXPECTED_ALEMBIC_HEAD]:
        raise RuntimeError(
            f"Expected alembic_version [{_EXPECTED_ALEMBIC_HEAD!r}], got {heads!r}"
        )

    dept_count = int(
        lock_conn.execute(text("SELECT COUNT(*) FROM public.department_directory")).scalar_one()
    )
    cat_count = int(
        lock_conn.execute(text("SELECT COUNT(*) FROM public.grievance_category_master")).scalar_one()
    )
    hist_count = int(
        lock_conn.execute(text("SELECT COUNT(*) FROM public.mock_grievance_history")).scalar_one()
    )
    if dept_count != 20 or cat_count != 30 or hist_count != 800:
        raise RuntimeError(
            f"Catalog tables must be ingested prior to PG tests: "
            f"depts={dept_count}, categories={cat_count}, history={hist_count}"
        )

    with runtime_engine.connect() as rt_conn:
        rt_row = (
            rt_conn.execute(
                text(
                    """
                    SELECT
                        current_database() AS db_name,
                        current_user AS role_name,
                        inet_server_port() AS server_port,
                        r.rolsuper AS is_super,
                        r.rolbypassrls AS bypass_rls,
                        has_schema_privilege(current_user, 'public', 'USAGE') AS has_usage,
                        has_schema_privilege(current_user, 'public', 'CREATE') AS has_create,
                        has_table_privilege(current_user, 'public.alembic_version', 'SELECT') AS can_read_alembic
                    FROM pg_roles r
                    WHERE r.rolname = current_user
                    """
                )
            )
            .mappings()
            .one()
        )
        rt_conn.rollback()

    if (
        rt_row["db_name"] != ALLOWED_PG_TEST_DATABASE
        or rt_row["server_port"] != ALLOWED_PG_TEST_PORT
        or rt_row["role_name"] != cfg.runtime_user
        or rt_row["role_name"] == mig_row["role_name"]
        or rt_row["role_name"].lower() == "postgres"
        or rt_row["is_super"]
        or rt_row["bypass_rls"]
        or not rt_row["has_usage"]
        or rt_row["has_create"]
        or rt_row["can_read_alembic"]
    ):
        raise RuntimeError(f"Unsafe runtime role live check: {dict(rt_row)}")

    return {
        "migrator": dict(mig_row),
        "runtime": dict(rt_row),
        "alembic_heads": heads,
        "catalog_counts": {
            "departments": dept_count,
            "categories": cat_count,
            "history": hist_count,
        },
    }


@pytest.fixture(scope="module")
def pg_env(request: pytest.FixtureRequest) -> Iterator[dict[str, object]]:
    """Provide validated dual-role PostgreSQL engines with exclusive session advisory lock."""
    try:
        cfg = resolve_pg_test_urls()
    except PgTestConfigError as exc:
        pytest.fail(str(exc), pytrace=False)

    if cfg is None:
        pytest.skip(
            "PostgreSQL integration tests skipped: PG_TEST_MIGRATOR_URL and "
            "PG_TEST_RUNTIME_URL are unset."
        )

    try:
        reject_parallel_xdist(request.config)
    except PgTestConfigError as exc:
        pytest.fail(str(exc), pytrace=False)

    report_plugin: _PgReportPlugin | None = None
    lock_engine: Engine | None = None
    lock_conn = None
    lock_pid: int | None = None
    lock_acquired = False
    migrator_engine: Engine | None = None
    runtime_engine: Engine | None = None

    primary_exc: BaseException | None = None
    try:
        report_plugin = _PgReportPlugin(request.module)
        request.config.pluginmanager.register(report_plugin)
        lock_engine = create_engine(
            cfg.migrator_url,
            poolclass=NullPool,
            isolation_level="AUTOCOMMIT",
            connect_args=_PG_CONNECT_ARGS,
        )
        migrator_engine = create_engine(
            cfg.migrator_url,
            pool_pre_ping=True,
            connect_args=_PG_CONNECT_ARGS,
        )
        runtime_engine = create_engine(
            cfg.runtime_url,
            pool_pre_ping=True,
            connect_args=_PG_CONNECT_ARGS,
        )

        lock_conn = lock_engine.connect()
        preflight = _verify_live_preflight(lock_conn, runtime_engine, cfg)

        lock_pid = int(lock_conn.execute(text("SELECT pg_backend_pid()")).scalar_one())
        lock_acquired = bool(
            lock_conn.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": PG_TEST_ADVISORY_LOCK_KEY},
            ).scalar_one()
        )
        if not lock_acquired:
            pytest.fail(
                "Another process holds the exclusive PostgreSQL advisory lock for grievance_test.",
                pytrace=False,
            )

        _truncate_operational_tables(migrator_engine)

        yield {
            "config": cfg,
            "preflight": preflight,
            "lock_pid": lock_pid,
            "migrator_engine": migrator_engine,
            "runtime_engine": runtime_engine,
            "migrator_session_factory": create_session_factory(migrator_engine),
            "runtime_session_factory": create_session_factory(runtime_engine),
        }
    except BaseException as exc:
        primary_exc = exc
    finally:
        cleanup_steps = []

        def _clear_overrides() -> None:
            app.dependency_overrides.clear()
            dispose_cached_engines()

        cleanup_steps.append(("clear_app_overrides", _clear_overrides))

        if lock_acquired and migrator_engine is not None:
            cleanup_steps.append(
                (
                    "final_truncate",
                    lambda eng=migrator_engine: _truncate_operational_tables(eng),
                )
            )

        if runtime_engine is not None:
            cleanup_steps.append(("dispose_runtime_engine", runtime_engine.dispose))
        if migrator_engine is not None:
            cleanup_steps.append(("dispose_migrator_engine", migrator_engine.dispose))

        if lock_acquired and lock_conn is not None:

            def _unlock_same_session() -> None:
                current_pid = int(
                    lock_conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                if current_pid != lock_pid:
                    raise RuntimeError(
                        f"Advisory unlock backend PID mismatch: {current_pid} != {lock_pid}"
                    )
                unlocked = bool(
                    lock_conn.execute(
                        text("SELECT pg_advisory_unlock(:key)"),
                        {"key": PG_TEST_ADVISORY_LOCK_KEY},
                    ).scalar_one()
                )
                if not unlocked:
                    raise RuntimeError("pg_advisory_unlock returned False.")

            cleanup_steps.append(("advisory_unlock", _unlock_same_session))

        if lock_conn is not None:
            cleanup_steps.append(("close_lock_conn", lock_conn.close))
        if lock_engine is not None:
            cleanup_steps.append(("dispose_lock_engine", lock_engine.dispose))
        if report_plugin is not None:
            cleanup_steps.append(
                (
                    "unregister_report_plugin",
                    lambda p=report_plugin: request.config.pluginmanager.unregister(p),
                )
            )

        # Preserve setup exception if present; if a module test already failed in call
        # (never setup failures), keep cleanup diagnostics non-fatal via warnings.
        had_module_call_failures = bool(
            report_plugin is not None and report_plugin.call_failures > 0
        )
        run_failure_safe_cleanup(
            cleanup_steps,
            primary_exc=primary_exc,
            suppress_raise_if_test_failed=(primary_exc is None and had_module_call_failures),
        )


@pytest.fixture()
def pg_clean_db(
    request: pytest.FixtureRequest,
    pg_env: dict[str, object],
) -> Iterator[dict[str, object]]:
    """Truncate operational tables before and after each PG test with safe cleanup."""
    migrator_engine: Engine = pg_env["migrator_engine"]  # type: ignore[assignment]
    _truncate_operational_tables(migrator_engine)
    primary_exc: BaseException | None = None
    try:
        yield pg_env
    except BaseException as exc:
        primary_exc = exc
    finally:
        cleanup_steps = [
            ("clear_overrides", app.dependency_overrides.clear),
            ("dispose_cached_engines", dispose_cached_engines),
            (
                "post_test_truncate",
                lambda: _truncate_operational_tables(migrator_engine),
            ),
        ]
        rep_call = getattr(request.node, "rep_call", None)
        had_call_failure = bool(rep_call is not None and rep_call.failed)
        run_failure_safe_cleanup(
            cleanup_steps,
            primary_exc=primary_exc,
            suppress_raise_if_test_failed=(primary_exc is None and had_call_failure),
            report=rep_call,
        )


def _seed_citizen_and_officer(
    db: Session,
    *,
    password_hash: str,
) -> tuple[User, User, User]:
    citizen = User(
        email=f"citizen-{uuid.uuid4().hex[:10]}@example.invalid",
        full_name="Test Citizen",
        password_hash=password_hash,
        role=UserRole.CITIZEN.value,
        department_id=None,
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    officer = User(
        email=f"officer-{uuid.uuid4().hex[:10]}@example.invalid",
        full_name="Test Officer",
        password_hash=password_hash,
        role=UserRole.OFFICER.value,
        department_id="D001",
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    admin = User(
        email=f"admin-{uuid.uuid4().hex[:10]}@example.invalid",
        full_name="Test Admin",
        password_hash=password_hash,
        role=UserRole.ADMIN.value,
        department_id=None,
        can_handle_sensitive=False,
        is_active=True,
        token_version=1,
    )
    db.add_all([citizen, officer, admin])
    db.flush()
    return citizen, officer, admin


def _create_standard_grievance(
    db: Session,
    *,
    citizen_id: str,
) -> Grievance:
    now = utc_now()
    grievance = Grievance(
        citizen_user_id=citizen_id,
        title="PG integration test grievance",
        complaint_text="Detailed PostgreSQL verification complaint text.",
        input_language="en",
        broad_location_taluka="Nanded",
        broad_location_locality="Vazirabad",
        citizen_confirmed=True,
        category_id="C001",
        department_id="D001",
        policy_category="Roads and Infrastructure",
        policy_subcategory="Potholes / damaged roads",
        policy_department_id="D001",
        policy_department_name="Public Works Department",
        policy_sla_days=5,
        policy_sensitive=False,
        policy_identity_hiding=False,
        policy_default_priority="HIGH",
        policy_auto_resolution_allowed=True,
        policy_requires_human_review=False,
        policy_auto_close_allowed=True,
        policy_routing_mode="STANDARD_ELIGIBLE",
        policy_note="Standard test policy",
        status=GrievanceStatus.SUBMITTED.value,
        priority="HIGH",
        resolution_actor=None,
        ai_auto_closed=False,
        resolution_summary=None,
        reopened_count=0,
        created_at=now,
        sla_due_at=now + timedelta(days=5),
        updated_at=now,
        resolved_at=None,
        closed_at=None,
        idempotency_key=f"pg-key-{uuid.uuid4().hex}",
        idempotency_request_hash="a" * 64,
    )
    db.add(grievance)
    db.flush()
    return grievance


def test_pg_preflight_identity_lock_schema_and_catalog(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 1: Verify live DB identity, advisory lock held by same backend PID, head, and catalog."""
    preflight = pg_clean_db["preflight"]
    assert isinstance(preflight, dict)
    assert preflight["migrator"]["db_name"] == ALLOWED_PG_TEST_DATABASE  # type: ignore[index]
    assert preflight["migrator"]["server_port"] == ALLOWED_PG_TEST_PORT  # type: ignore[index]
    assert preflight["migrator"]["public_owner"] == preflight["migrator"]["role_name"]  # type: ignore[index]
    assert preflight["migrator"]["is_super"] is False  # type: ignore[index]
    assert preflight["runtime"]["is_super"] is False  # type: ignore[index]
    assert preflight["runtime"]["has_usage"] is True  # type: ignore[index]
    assert preflight["runtime"]["has_create"] is False  # type: ignore[index]
    assert preflight["runtime"]["can_read_alembic"] is False  # type: ignore[index]
    assert preflight["alembic_heads"] == [_EXPECTED_ALEMBIC_HEAD]
    assert preflight["catalog_counts"] == {"departments": 20, "categories": 30, "history": 800}

    # Verify the advisory lock is currently held by this session's exact backend PID
    # and a second independent connection fails immediately with pg_try_advisory_lock() == False.
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]
    lock_pid = pg_clean_db["lock_pid"]
    with runtime_engine.connect() as probe:
        holder_pid = probe.execute(
            text(
                "SELECT pid FROM pg_locks "
                "WHERE locktype = 'advisory' AND objsubid = 1 AND granted IS TRUE "
                "AND ((classid::bigint << 32) | (objid::bigint & 4294967295)) = :key"
            ),
            {"key": PG_TEST_ADVISORY_LOCK_KEY},
        ).scalar_one_or_none()
        assert holder_pid == lock_pid
        second_acquire = bool(
            probe.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": PG_TEST_ADVISORY_LOCK_KEY},
            ).scalar_one()
        )
        if second_acquire:
            probe.execute(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": PG_TEST_ADVISORY_LOCK_KEY},
            )
        probe.rollback()
        assert second_acquire is False


def test_pg_jsonb_roundtrip_containment_and_audit_check_constraints(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 2: Verify real PostgreSQL JSONB persistence, @> queries, and audit CHECK constraints."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Test nested JSON round-trip alongside direct AuditLog containment without CAST
    with runtime_sf() as db:
        citizen, _, _ = _seed_citizen_and_officer(db, password_hash=pw_hash)
        rbac_audit = add_success_audit(
            db,
            action=AuditAction.AUTH_CITIZEN_REGISTERED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen.user_id,
            resource_type=AuditResourceType.USER,
            resource_id=citizen.user_id,
            metadata={"role": "CITIZEN", "outcome_reason": "registered"},
        )
        nested_audit = AuditLog(
            actor_type=AuditActorType.SYSTEM.value,
            actor_user_id=None,
            action=AuditAction.RBAC_ACCESS_DENIED.value,
            resource_type=AuditResourceType.AUTH.value,
            resource_id=None,
            outcome=AuditOutcome.DENIED.value,
            retention_class=AuditRetentionClass.PROTECTED.value,
            is_identity_protected=False,
            summary="RBAC nested JSONB check.",
            metadata_json={
                "required_roles": ["ADMIN", "OFFICER"],
                "actual_role": "CITIZEN",
                "nested": {"flags": [True, False], "count": 2},
            },
        )
        db.add(nested_audit)
        entry = add_success_audit(
            db,
            action=AuditAction.GRIEVANCE_SUBMITTED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen.user_id,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=str(uuid.uuid4()),
            policy_sensitive=True,
            policy_identity_hiding=True,
            has_grievance=True,
            metadata={
                "category_id": "C017",
                "department_id": "D005",
                "initial_status": "UNDER_HUMAN_REVIEW",
                "policy_sensitive": True,
                "policy_identity_hiding": True,
                "policy_requires_human_review": True,
                "policy_routing_mode": "HUMAN_REVIEW_REQUIRED",
                "input_language": "mr",
                "outcome_reason": "created",
            },
        )
        db.commit()
        audit_id = entry.audit_id
        nested_audit_id = nested_audit.audit_id
        rbac_audit_id = rbac_audit.audit_id
        citizen_id = citizen.user_id

    # Independent fresh read session checks PostgreSQL column type, JSONB round-trip & @> containment
    with runtime_sf() as db:
        pg_type = db.execute(
            text("SELECT pg_typeof(metadata_json)::text FROM public.audit_logs WHERE audit_id = :aid"),
            {"aid": audit_id},
        ).scalar_one()
        assert pg_type == "jsonb"

        matched_id = db.scalar(
            select(AuditLog.audit_id).where(
                type_coerce(AuditLog.metadata_json, JSONB).contains(
                    {"category_id": "C017", "input_language": "mr"}
                )
            )
        )
        assert matched_id == audit_id

        nested_matched_id = db.scalar(
            select(AuditLog.audit_id).where(
                type_coerce(AuditLog.metadata_json, JSONB).contains(
                    {"nested": {"flags": [True, False], "count": 2}}
                )
            )
        )
        assert nested_matched_id == nested_audit_id

        fetched = db.get(AuditLog, audit_id)
        fetched_nested = db.get(AuditLog, nested_audit_id)
        assert fetched is not None and fetched_nested is not None
        assert fetched.metadata_json["policy_sensitive"] is True
        assert fetched.retention_class == AuditRetentionClass.PROTECTED.value
        assert fetched.is_identity_protected is True
        assert fetched_nested.metadata_json == {
            "required_roles": ["ADMIN", "OFFICER"],
            "actual_role": "CITIZEN",
            "nested": {"flags": [True, False], "count": 2},
        }
        assert db.get(AuditLog, rbac_audit_id) is not None

        # Cover all 9 audit_logs CHECK constraints from migration 0005 in isolated savepoints
        invalid_rows = [
            # 1. valid_audit_actor_type
            AuditLog(
                actor_type="INVALID_ACTOR",
                actor_user_id=None,
                action="AUTH_LOGIN",
                resource_type="AUTH",
                resource_id=None,
                outcome="FAILURE",
                retention_class="STANDARD",
                is_identity_protected=False,
                summary="Invalid actor type",
                metadata_json={},
            ),
            # 2a. audit_actor_user_consistency (human role missing actor_user_id)
            AuditLog(
                actor_type="CITIZEN",
                actor_user_id=None,
                action="GRIEVANCE_SUBMITTED",
                resource_type="GRIEVANCE",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="STANDARD",
                is_identity_protected=False,
                summary="Invalid actor consistency missing user",
                metadata_json={},
            ),
            # 2b. audit_actor_user_consistency (non-human actor with actor_user_id)
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=citizen_id,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="USER",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="Invalid actor consistency unexpected user",
                metadata_json={},
            ),
            # 3. valid_audit_resource_type
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="BAD_RESOURCE",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="Invalid resource type",
                metadata_json={},
            ),
            # 4. valid_audit_outcome
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="USER",
                resource_id=None,
                outcome="UNKNOWN",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="Invalid outcome",
                metadata_json={},
            ),
            # 5. valid_audit_retention_class
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="USER",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="FOREVER",
                is_identity_protected=False,
                summary="Invalid retention class",
                metadata_json={},
            ),
            # 6. identity_protected_requires_protected_retention
            AuditLog(
                actor_type="CITIZEN",
                actor_user_id=citizen_id,
                action="GRIEVANCE_SUBMITTED",
                resource_type="GRIEVANCE",
                resource_id=str(uuid.uuid4()),
                outcome="SUCCESS",
                retention_class="STANDARD",
                is_identity_protected=True,
                summary="Invalid retention for identity-protected row",
                metadata_json={"outcome_reason": "created"},
            ),
            # 7a. ai_metadata_only_for_ai_system (agent_name on non-AI actor)
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="USER",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="Invalid AI agent metadata",
                metadata_json={"outcome_reason": "provisioned"},
                agent_name="intake_agent",
                model_name=None,
            ),
            # 7b. ai_metadata_only_for_ai_system (model_name on non-AI actor)
            AuditLog(
                actor_type="ANONYMOUS",
                actor_user_id=None,
                action="AUTH_LOGIN",
                resource_type="AUTH",
                resource_id=None,
                outcome="FAILURE",
                retention_class="STANDARD",
                is_identity_protected=False,
                summary="Invalid AI model metadata",
                metadata_json={},
                agent_name=None,
                model_name="gemini-2.5-flash",
            ),
            # 8. non_blank_audit_action
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="   ",
                resource_type="USER",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="Blank action invalid",
                metadata_json={},
            ),
            # 9. non_blank_audit_summary
            AuditLog(
                actor_type="SYSTEM",
                actor_user_id=None,
                action="ADMIN_BOOTSTRAP_CREATED",
                resource_type="USER",
                resource_id=None,
                outcome="SUCCESS",
                retention_class="PROTECTED",
                is_identity_protected=False,
                summary="   ",
                metadata_json={},
            ),
        ]
        for bad_row in invalid_rows:
            with pytest.raises(IntegrityError) as exc_info:
                with db.begin_nested():
                    db.add(bad_row)
                    db.flush()
            assert _sqlstate(exc_info.value) == "23514"

        # Transaction remains healthy after savepoint rollbacks
        assert db.scalar(select(func.count(AuditLog.audit_id))) == 3


def test_pg_append_only_update_delete_and_truncate_protections(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 3: Verify append-only audit/history protections, assignment triggers, and grievance mutability."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    migrator_engine: Engine = pg_clean_db["migrator_engine"]  # type: ignore[assignment]
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    with runtime_sf() as db:
        citizen, officer, admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        grievance = _create_standard_grievance(db, citizen_id=citizen.user_id)
        active_assign = GrievanceAssignment(
            grievance_id=grievance.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Active assignment for trigger checks",
            is_active=True,
            assigned_at=utc_now(),
        )
        ended_assign_g = _create_standard_grievance(db, citizen_id=citizen.user_id)
        now = utc_now()
        terminated_assign = GrievanceAssignment(
            grievance_id=ended_assign_g.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Terminated assignment for immutability check",
            is_active=False,
            assigned_at=now - timedelta(minutes=5),
            ended_at=now,
            ended_by_user_id=admin.user_id,
            ended_reason=AssignmentEndedReason.REASSIGNED.value,
        )
        hist = GrievanceStatusHistory(
            grievance_id=grievance.grievance_id,
            from_status=None,
            to_status=GrievanceStatus.SUBMITTED.value,
            actor_type=HistoryActorType.CITIZEN.value,
            actor_user_id=citizen.user_id,
            citizen_summary="Grievance submitted.",
            internal_note=None,
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=utc_now(),
        )
        db.add_all([active_assign, terminated_assign, hist])
        audit = add_success_audit(
            db,
            action=AuditAction.AUTH_CITIZEN_REGISTERED,
            actor_type=AuditActorType.CITIZEN,
            actor_user_id=citizen.user_id,
            resource_type=AuditResourceType.USER,
            resource_id=citizen.user_id,
            metadata={"role": "CITIZEN", "outcome_reason": "registered"},
        )
        db.commit()
        audit_id = audit.audit_id
        expected_audit_summary = audit.summary
        history_id = hist.history_id
        grievance_id = grievance.grievance_id
        active_assign_id = active_assign.assignment_id
        terminated_assign_id = terminated_assign.assignment_id
        officer_id = officer.user_id
        admin_id = admin.user_id

    # A. Under grs_app_runtime: append-only tables block UPDATE, DELETE, TRUNCATE via privileges (42501)
    runtime_denied_sql = [
        ("UPDATE public.audit_logs SET summary = 'tampered' WHERE audit_id = :id", {"id": audit_id}),
        ("DELETE FROM public.audit_logs WHERE audit_id = :id", {"id": audit_id}),
        ("TRUNCATE TABLE public.audit_logs", {}),
        (
            "UPDATE public.grievance_status_history SET citizen_summary = 'tampered' WHERE history_id = :id",
            {"id": history_id},
        ),
        ("DELETE FROM public.grievance_status_history WHERE history_id = :id", {"id": history_id}),
        ("TRUNCATE TABLE public.grievance_status_history", {}),
    ]
    with runtime_engine.connect() as conn:
        for sql_str, params in runtime_denied_sql:
            with pytest.raises(ProgrammingError) as exc_info:
                with conn.begin_nested():
                    conn.execute(text(sql_str), params)
            assert _sqlstate(exc_info.value) == "42501"
        conn.rollback()

    # B. Under grs_migrator (table owner): PL/pgSQL triggers independently enforce append-only on
    #    audit_logs & grievance_status_history, immutability on grievance_assignments, and
    #    immutable-column / no-delete protections on grievances (while lifecycle fields remain mutable).
    owner_trigger_checks = [
        (
            "UPDATE public.audit_logs SET summary = 'owner-tamper' WHERE audit_id = :id",
            {"id": audit_id},
            "Audit logs are strictly append-only",
        ),
        (
            "DELETE FROM public.audit_logs WHERE audit_id = :id",
            {"id": audit_id},
            "Audit logs are strictly append-only",
        ),
        (
            "UPDATE public.grievance_status_history SET citizen_summary = 'owner-tamper' WHERE history_id = :id",
            {"id": history_id},
            "Grievance status history is strictly append-only",
        ),
        (
            "DELETE FROM public.grievance_status_history WHERE history_id = :id",
            {"id": history_id},
            "Grievance status history is strictly append-only",
        ),
        (
            "UPDATE public.grievance_assignments SET officer_user_id = :uid WHERE assignment_id = :id",
            {"uid": admin_id, "id": active_assign_id},
            "Immutable assignment column officer_user_id cannot be modified",
        ),
        (
            "UPDATE public.grievance_assignments SET ended_reason = 'RESOLVED' WHERE assignment_id = :id",
            {"id": terminated_assign_id},
            f"Terminated assignment {terminated_assign_id} cannot be modified",
        ),
        (
            "DELETE FROM public.grievance_assignments WHERE assignment_id = :id",
            {"id": active_assign_id},
            "Grievance assignment records cannot be deleted",
        ),
        (
            "UPDATE public.grievances SET title = 'tampered' WHERE grievance_id = :id",
            {"id": grievance_id},
            "Immutable grievance column title cannot be modified",
        ),
        (
            "DELETE FROM public.grievances WHERE grievance_id = :id",
            {"id": grievance_id},
            "Grievance records cannot be deleted",
        ),
    ]
    with migrator_engine.connect() as conn:
        for sql_str, params, expected_msg in owner_trigger_checks:
            with pytest.raises((InternalError, DBAPIError)) as exc_info:
                with conn.begin_nested():
                    conn.execute(text(sql_str), params)
            assert _sqlstate(exc_info.value) == "P0001"
            assert expected_msg in str(exc_info.value)

        # Confirm grievances is NOT append-only: legitimate mutable lifecycle update succeeds
        with conn.begin_nested():
            conn.execute(
                text("UPDATE public.grievances SET status = :st WHERE grievance_id = :id"),
                {"st": GrievanceStatus.UNDER_HUMAN_REVIEW.value, "id": grievance_id},
            )
        conn.commit()

    # C. Independent fresh session verifies rejected mutations left rows and original values intact
    with runtime_sf() as db:
        assert db.scalar(select(func.count(AuditLog.audit_id))) == 1
        assert db.scalar(select(func.count(GrievanceStatusHistory.history_id))) == 1
        assert db.scalar(select(func.count(GrievanceAssignment.assignment_id))) == 2
        assert db.scalar(select(func.count(Grievance.grievance_id))) == 2

        persisted_audit = db.get(AuditLog, audit_id)
        persisted_hist = db.get(GrievanceStatusHistory, history_id)
        persisted_active_a = db.get(GrievanceAssignment, active_assign_id)
        persisted_term_a = db.get(GrievanceAssignment, terminated_assign_id)
        persisted_g = db.get(Grievance, grievance_id)

        assert persisted_audit is not None and persisted_audit.summary == expected_audit_summary
        assert persisted_hist is not None and persisted_hist.citizen_summary == "Grievance submitted."
        assert persisted_active_a is not None and persisted_active_a.officer_user_id == officer_id
        assert (
            persisted_term_a is not None
            and persisted_term_a.ended_reason == AssignmentEndedReason.REASSIGNED.value
        )
        assert persisted_g is not None and persisted_g.title == "PG integration test grievance"
        assert persisted_g.status == GrievanceStatus.UNDER_HUMAN_REVIEW.value


def test_pg_runtime_least_privilege_boundaries_and_for_update_returning(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 4: Verify column-level UPDATE, denied DDL/DELETE/immutable writes, and FOR UPDATE/RETURNING."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    with runtime_sf() as db:
        citizen, officer, admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        secondary_officer = User(
            email=f"officer2-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Secondary Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(secondary_officer)
        db.flush()
        grievance = _create_standard_grievance(db, citizen_id=citizen.user_id)
        assignment = GrievanceAssignment(
            grievance_id=grievance.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Initial runtime privilege test",
            is_active=True,
            assigned_at=utc_now(),
        )
        db.add(assignment)
        mock_history_id = db.scalar(
            select(MockGrievanceHistory.grievance_id)
            .order_by(MockGrievanceHistory.grievance_id.asc())
            .limit(1)
        )
        assert mock_history_id is not None
        db.commit()
        citizen_id = citizen.user_id
        officer_id = officer.user_id
        secondary_officer_id = secondary_officer.user_id
        admin_id = admin.user_id
        grievance_id = grievance.grievance_id
        assignment_id = assignment.assignment_id

    # A. Denied operations under grs_app_runtime (isolated via savepoints, SQLSTATE 42501)
    denied_statements = [
        ("CREATE TABLE public.should_fail_ddl (id int)", {}),
        ("SELECT version_num FROM public.alembic_version", {}),
        ("UPDATE public.department_directory SET notes = 'tampered' WHERE department_id = 'D001'", {}),
        ("DELETE FROM public.department_directory WHERE department_id = 'D001'", {}),
        ("UPDATE public.grievance_category_master SET sla_days = 99 WHERE category_id = 'C001'", {}),
        ("UPDATE public.mock_grievance_history SET status = 'CLOSED' WHERE grievance_id = :mid", {"mid": mock_history_id}),
        ("DELETE FROM public.mock_grievance_history WHERE grievance_id = :mid", {"mid": mock_history_id}),
        ("UPDATE public.users SET email = 'tampered@example.invalid' WHERE user_id = :uid", {"uid": citizen_id}),
        ("UPDATE public.users SET user_id = :new_id WHERE user_id = :uid", {"new_id": str(uuid.uuid4()), "uid": citizen_id}),
        ("UPDATE public.users SET created_at = NOW() WHERE user_id = :uid", {"uid": citizen_id}),
        ("DELETE FROM public.users WHERE user_id = :uid", {"uid": citizen_id}),
        ("UPDATE public.grievances SET title = 'tampered' WHERE grievance_id = :gid", {"gid": grievance_id}),
        ("UPDATE public.grievances SET citizen_user_id = :uid WHERE grievance_id = :gid", {"uid": officer_id, "gid": grievance_id}),
        ("UPDATE public.grievances SET policy_sla_days = 99 WHERE grievance_id = :gid", {"gid": grievance_id}),
        ("UPDATE public.grievances SET priority = 'LOW' WHERE grievance_id = :gid", {"gid": grievance_id}),
        ("DELETE FROM public.grievances WHERE grievance_id = :gid", {"gid": grievance_id}),
        (
            "UPDATE public.grievance_assignments SET officer_user_id = :uid WHERE assignment_id = :aid",
            {"uid": admin_id, "aid": assignment_id},
        ),
        (
            "UPDATE public.grievance_assignments SET assignment_reason = 'tampered' WHERE assignment_id = :aid",
            {"aid": assignment_id},
        ),
        (
            "UPDATE public.grievance_assignments SET assigned_at = NOW() WHERE assignment_id = :aid",
            {"aid": assignment_id},
        ),
        ("DELETE FROM public.grievance_assignments WHERE assignment_id = :aid", {"aid": assignment_id}),
    ]

    with runtime_engine.connect() as conn:
        for sql_str, params in denied_statements:
            with pytest.raises(ProgrammingError) as exc_info:
                with conn.begin_nested():
                    conn.execute(text(sql_str), params)
            assert _sqlstate(exc_info.value) == "42501"
        conn.rollback()

    # B. Permitted SELECT, SELECT ... FOR UPDATE, ALL granted column UPDATEs, and RETURNING under grs_app_runtime
    rotated_pw_hash = hash_password("RotatedStrongPass!456")
    with runtime_sf() as db:
        depts = db.scalar(select(func.count(DepartmentDirectory.department_id)))
        cats = db.scalar(select(func.count(GrievanceCategoryMaster.category_id)))
        hist = db.scalar(select(func.count(MockGrievanceHistory.grievance_id)))
        assert (depts, cats, hist) == (20, 30, 800)

        # Lock via real PostgreSQL SELECT ... FOR UPDATE (global order: users -> grievances -> assignments)
        locked_users = _lock_users(db, [officer_id, secondary_officer_id, admin_id])
        locked_g = _lock_grievance(db, grievance_id)
        locked_assigns = _lock_active_assignments(db, grievance_id)
        assert locked_g is not None and len(locked_assigns) == 1

        # Exercise all 9 granted columns on users:
        # full_name, password_hash, role, department_id, can_handle_sensitive,
        # is_active, token_version, updated_at (onupdate), last_login_at
        locked_officer = locked_users[officer_id]
        locked_officer.full_name = "Updated Officer Name"
        locked_officer.password_hash = rotated_pw_hash
        locked_officer.department_id = "D002"
        locked_officer.can_handle_sensitive = True
        locked_officer.token_version = User.token_version + 1
        locked_officer.last_login_at = utc_now()

        locked_secondary = locked_users[secondary_officer_id]
        locked_secondary.role = UserRole.CITIZEN.value
        locked_secondary.department_id = None
        locked_secondary.is_active = False

        # Exercise all 4 granted columns on grievance_assignments
        now = utc_now()
        locked_assigns[0].is_active = False
        locked_assigns[0].ended_at = now
        locked_assigns[0].ended_by_user_id = admin_id
        locked_assigns[0].ended_reason = AssignmentEndedReason.RESOLVED.value

        # Exercise all 9 granted columns on grievances in phase transitions:
        # department_id, status, resolution_actor, ai_auto_closed,
        # resolution_summary, resolved_at, closed_at, reopened_count, updated_at
        locked_g.department_id = "D002"
        locked_g.status = GrievanceStatus.RESOLVED.value
        locked_g.resolution_summary = "Resolved under least-privilege column grants."
        locked_g.resolution_actor = "HUMAN_OFFICER"
        locked_g.ai_auto_closed = False
        locked_g.resolved_at = now
        locked_g.updated_at = now
        db.flush()

        # Exercises closed_at, reopened_count, and UPDATE ... RETURNING token_version
        close_time = utc_now()
        locked_g.status = GrievanceStatus.CLOSED.value
        locked_g.closed_at = close_time
        locked_g.updated_at = close_time
        db.flush()

        reopen_time = utc_now()
        locked_g.status = GrievanceStatus.REOPENED.value
        locked_g.reopened_count += 1
        locked_g.resolution_summary = None
        locked_g.resolution_actor = None
        locked_g.resolved_at = None
        locked_g.closed_at = None
        locked_g.updated_at = reopen_time
        db.flush()

        assert locked_officer.token_version == 2
        assert locked_g.status == GrievanceStatus.REOPENED.value
        assert locked_g.reopened_count == 1
        db.commit()

    # Independent fresh connection confirms persistence
    with runtime_sf() as db:
        persisted_user = db.get(User, officer_id)
        persisted_secondary = db.get(User, secondary_officer_id)
        persisted_g = db.get(Grievance, grievance_id)
        persisted_a = db.get(GrievanceAssignment, assignment_id)
        assert persisted_user is not None
        assert persisted_user.token_version == 2
        assert persisted_user.full_name == "Updated Officer Name"
        assert persisted_user.password_hash == rotated_pw_hash
        assert persisted_user.department_id == "D002"
        assert persisted_user.can_handle_sensitive is True
        assert persisted_user.last_login_at is not None

        assert persisted_secondary is not None
        assert persisted_secondary.role == UserRole.CITIZEN.value
        assert persisted_secondary.department_id is None
        assert persisted_secondary.is_active is False

        assert persisted_g is not None
        assert persisted_g.department_id == "D002"
        assert persisted_g.status == GrievanceStatus.REOPENED.value
        assert persisted_g.reopened_count == 1

        assert persisted_a is not None
        assert persisted_a.is_active is False
        assert persisted_a.ended_reason == AssignmentEndedReason.RESOLVED.value


def test_pg_transaction_rollback_atomicity_and_failure_audit(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 5: Verify real PG constraint rollback atomicity and clean post-rollback failure audit."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Seed an ASSIGNED grievance whose active assignment has assigned_at in the future.
    # Ending this assignment during RESOLVED transition violates PG CHECK active_ended_consistency
    # (ended_at >= assigned_at) inside officer_transition_grievance's real commit() path.
    with runtime_sf() as db:
        citizen, officer, admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        grievance = _create_standard_grievance(db, citizen_id=citizen.user_id)
        grievance.status = GrievanceStatus.ASSIGNED.value
        submitted_at = grievance.created_at
        assignment = GrievanceAssignment(
            grievance_id=grievance.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Seed assignment for PG rollback atomicity check",
            is_active=True,
            assigned_at=utc_now() + timedelta(minutes=10),
        )
        init_hist = GrievanceStatusHistory(
            grievance_id=grievance.grievance_id,
            from_status=None,
            to_status=GrievanceStatus.SUBMITTED.value,
            actor_type=HistoryActorType.CITIZEN.value,
            actor_user_id=citizen.user_id,
            citizen_summary="Grievance submitted.",
            internal_note=None,
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=submitted_at,
        )
        assign_hist = GrievanceStatusHistory(
            grievance_id=grievance.grievance_id,
            from_status=GrievanceStatus.SUBMITTED.value,
            to_status=GrievanceStatus.ASSIGNED.value,
            actor_type=HistoryActorType.ADMIN.value,
            actor_user_id=admin.user_id,
            citizen_summary="Assigned to officer.",
            internal_note="Initial assignment.",
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=submitted_at + timedelta(seconds=1),
        )
        db.add_all([assignment, init_hist, assign_hist])
        db.commit()
        officer_id = officer.user_id
        grievance_id = grievance.grievance_id
        assignment_id = assignment.assignment_id

    corr_id = str(uuid.uuid4())
    with runtime_sf() as db:
        live_officer = db.get(User, officer_id)
        assert live_officer is not None

        token = _correlation_id_ctx.set(corr_id)
        try:
            with pytest.raises(IntegrityError) as exc_info:
                officer_transition_grievance(
                    db,
                    officer=live_officer,
                    grievance_id=grievance_id,
                    payload=OfficerTransitionRequest(
                        target_status=OfficerTransitionAction.RESOLVED,
                        resolution_summary="Must roll back on PG constraint failure.",
                    ),
                )
        finally:
            _correlation_id_ctx.reset(token)

        assert _sqlstate(exc_info.value) == "23514"
        assert "active_ended_consistency" in str(exc_info.value)

        # Same session must remain usable without 25P02 InFailedSqlTransaction
        same_sess_failure_audits = int(
            db.scalar(
                select(func.count(AuditLog.audit_id)).where(
                    AuditLog.action == AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                    AuditLog.resource_id == grievance_id,
                    AuditLog.outcome == AuditOutcome.FAILURE.value,
                )
            )
            or 0
        )
        assert same_sess_failure_audits == 1

        # Independent session verifies complete business rollback and clean failure audit persistence
        with runtime_sf() as verify_db:
            persisted_g = verify_db.get(Grievance, grievance_id)
            assert persisted_g is not None
            assert persisted_g.status == GrievanceStatus.ASSIGNED.value
            assert persisted_g.resolution_summary is None
            assert persisted_g.resolution_actor is None
            assert persisted_g.resolved_at is None

            persisted_a = verify_db.get(GrievanceAssignment, assignment_id)
            assert persisted_a is not None
            assert persisted_a.is_active is True
            assert persisted_a.ended_at is None
            assert persisted_a.ended_by_user_id is None
            assert persisted_a.ended_reason is None

            hist_count = int(
                verify_db.scalar(
                    select(func.count(GrievanceStatusHistory.history_id)).where(
                        GrievanceStatusHistory.grievance_id == grievance_id
                    )
                )
                or 0
            )
            assert hist_count == 2

            success_audits = int(
                verify_db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.action == AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                        AuditLog.resource_id == grievance_id,
                        AuditLog.outcome == AuditOutcome.SUCCESS.value,
                    )
                )
                or 0
            )
            assert success_audits == 0

            failure_rows = list(
                verify_db.scalars(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                        AuditLog.resource_id == grievance_id,
                        AuditLog.outcome == AuditOutcome.FAILURE.value,
                    )
                ).all()
            )
            assert len(failure_rows) == 1
            fail_audit = failure_rows[0]
            assert fail_audit.actor_type == AuditActorType.OFFICER.value
            assert fail_audit.actor_user_id == officer_id
            assert fail_audit.correlation_id == corr_id
            assert fail_audit.metadata_json["outcome_reason"] == "db_error"
            assert fail_audit.metadata_json["assignment_id"] == assignment_id
            assert fail_audit.metadata_json["from_status"] == GrievanceStatus.ASSIGNED.value

        # Original session continues working cleanly for subsequent write commits
        progressed_g, _, _ = officer_transition_grievance(
            db,
            officer=live_officer,
            grievance_id=grievance_id,
            payload=OfficerTransitionRequest(
                target_status=OfficerTransitionAction.IN_PROGRESS,
                citizen_summary="Work resumed after rollback verification.",
            ),
        )
        assert progressed_g.status == GrievanceStatus.IN_PROGRESS.value


def _run_two_workers(
    fn1: Callable[[], object],
    fn2: Callable[[], object],
    *,
    barrier: threading.Barrier | None = None,
) -> list[tuple[str, object]]:
    """Run two worker callables concurrently and always join both before returning."""
    outcomes: list[tuple[str, object] | None] = [None, None]

    def _target(idx: int, fn: Callable[[], object]) -> None:
        try:
            outcomes[idx] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001 - capture worker failures cleanly
            outcomes[idx] = ("err", exc)
            if barrier is not None:
                try:
                    barrier.abort()
                except Exception:
                    pass

    t1 = threading.Thread(target=_target, args=(0, fn1), daemon=True)
    t2 = threading.Thread(target=_target, args=(1, fn2), daemon=True)
    t1.start()
    t2.start()
    try:
        t1.join(timeout=12)
        t2.join(timeout=12)
    finally:
        if t1.is_alive() or t2.is_alive():
            if barrier is not None:
                try:
                    barrier.abort()
                except Exception:
                    pass
            t1.join(timeout=5)
            t2.join(timeout=5)

    assert not t1.is_alive() and not t2.is_alive(), "Concurrent PG worker thread failed to finish."
    assert outcomes[0] is not None and outcomes[1] is not None
    return [outcomes[0], outcomes[1]]


def _create_protected_grievance(
    db: Session,
    *,
    citizen_id: str,
    status_value: str = GrievanceStatus.ASSIGNED.value,
) -> Grievance:
    now = utc_now()
    grievance = Grievance(
        citizen_user_id=citizen_id,
        title="Protected PG integration test grievance",
        complaint_text="Confidential protected complaint text for PG TOCTOU verification.",
        input_language="en",
        broad_location_taluka="Nanded",
        broad_location_locality="Vazirabad",
        citizen_confirmed=True,
        category_id="C010",
        department_id="D005",
        policy_category="Street Lighting and Electricity",
        policy_subcategory="Exposed wire / electrical hazard",
        policy_department_id="D005",
        policy_department_name="Electricity Distribution Department",
        policy_sla_days=1,
        policy_sensitive=True,
        policy_identity_hiding=True,
        policy_default_priority="CRITICAL",
        policy_auto_resolution_allowed=False,
        policy_requires_human_review=True,
        policy_auto_close_allowed=False,
        policy_routing_mode="HUMAN_REVIEW_REQUIRED",
        policy_note="Mandatory human review; never auto-close.",
        status=status_value,
        priority="CRITICAL",
        resolution_actor=None,
        ai_auto_closed=False,
        resolution_summary=None,
        reopened_count=0,
        created_at=now,
        sla_due_at=now + timedelta(days=1),
        updated_at=now,
        resolved_at=None,
        closed_at=None,
        idempotency_key=f"pg-prot-key-{uuid.uuid4().hex}",
        idempotency_request_hash="b" * 64,
    )
    db.add(grievance)
    db.flush()
    return grievance


def test_pg_concurrent_assignment_reassignment_and_officer_revocation(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 6: Verify PG FOR UPDATE serialization for concurrent assign/reassign and deactivation."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Scenario A: Two distinct admins concurrently assign two distinct eligible officers
    # so Step 1 user locks do not serialize early and both race on _lock_grievance().
    with runtime_sf() as db:
        citizen, officer1, admin1 = _seed_citizen_and_officer(db, password_hash=pw_hash)
        admin2 = User(
            email=f"admin2-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Second Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer2 = User(
            email=f"officer2-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Second Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add_all([admin2, officer2])
        db.flush()
        g_a = _create_standard_grievance(db, citizen_id=citizen.user_id)
        db.add(
            GrievanceStatusHistory(
                grievance_id=g_a.grievance_id,
                from_status=None,
                to_status=GrievanceStatus.SUBMITTED.value,
                actor_type=HistoryActorType.CITIZEN.value,
                actor_user_id=citizen.user_id,
                citizen_summary="Grievance submitted.",
                internal_note=None,
                outcome_summary=None,
                outcome_actor=None,
                outcome_at=None,
                created_at=g_a.created_at,
            )
        )
        db.commit()
        admin1_id = admin1.user_id
        admin2_id = admin2.user_id
        officer1_id = officer1.user_id
        officer2_id = officer2.user_id
        gid_a = g_a.grievance_id

    barrier_a = threading.Barrier(2, timeout=8)

    def _assign_worker(admin_uid: str, target_officer_uid: str, reason: str) -> str:
        with runtime_sf() as wdb:
            adm_obj = wdb.get(User, admin_uid)
            assert adm_obj is not None
            barrier_a.wait()
            g_out, _, _ = admin_assign_grievance(
                wdb,
                acting_admin=adm_obj,
                grievance_id=gid_a,
                payload=AdminAssignGrievanceRequest(
                    officer_user_id=target_officer_uid,
                    assignment_reason=reason,
                ),
            )
            return g_out.status

    results_a = _run_two_workers(
        lambda: _assign_worker(admin1_id, officer1_id, "Concurrent assign 1"),
        lambda: _assign_worker(admin2_id, officer2_id, "Concurrent assign 2"),
        barrier=barrier_a,
    )
    assert all(kind == "ok" and val == GrievanceStatus.ASSIGNED.value for kind, val in results_a), results_a

    with runtime_sf() as db:
        g_row = db.get(Grievance, gid_a)
        assert g_row is not None
        assert g_row.status == GrievanceStatus.ASSIGNED.value
        assert g_row.department_id == "D001"

        assigns = list(
            db.scalars(
                select(GrievanceAssignment)
                .where(GrievanceAssignment.grievance_id == gid_a)
                .order_by(GrievanceAssignment.assigned_at.asc(), GrievanceAssignment.assignment_id.asc())
            ).all()
        )
        assert len(assigns) == 2
        active = [a for a in assigns if a.is_active]
        ended = [a for a in assigns if not a.is_active]
        assert len(active) == 1 and len(ended) == 1
        assert {active[0].officer_user_id, ended[0].officer_user_id} == {officer1_id, officer2_id}
        assert active[0].ended_at is None and active[0].ended_reason is None
        assert ended[0].ended_at is not None
        assert ended[0].ended_reason == AssignmentEndedReason.REASSIGNED.value

        hist_rows = list(
            db.scalars(
                select(GrievanceStatusHistory)
                .where(GrievanceStatusHistory.grievance_id == gid_a)
                .order_by(GrievanceStatusHistory.created_at.asc(), GrievanceStatusHistory.history_id.asc())
            ).all()
        )
        assert [(h.from_status, h.to_status) for h in hist_rows] == [
            (None, GrievanceStatus.SUBMITTED.value),
            (GrievanceStatus.SUBMITTED.value, GrievanceStatus.ASSIGNED.value),
            (GrievanceStatus.ASSIGNED.value, GrievanceStatus.ASSIGNED.value),
        ]

        assign_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.resource_id == gid_a,
                    AuditLog.action.in_(
                        [
                            AuditAction.GRIEVANCE_ASSIGNED.value,
                            AuditAction.GRIEVANCE_REASSIGNED.value,
                        ]
                    ),
                )
            ).all()
        )
        assert len(assign_audits) == 2
        assert {a.action for a in assign_audits} == {
            AuditAction.GRIEVANCE_ASSIGNED.value,
            AuditAction.GRIEVANCE_REASSIGNED.value,
        }
        assert all(a.outcome == AuditOutcome.SUCCESS.value for a in assign_audits)

    # Scenario B: Concurrent admin_assign_grievance vs admin_update_user (officer deactivation)
    with runtime_sf() as db:
        citizen_b, officer_b, admin_b1 = _seed_citizen_and_officer(db, password_hash=pw_hash)
        admin_b2 = User(
            email=f"admin-b2-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Admin B2",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(admin_b2)
        db.flush()
        g_b = _create_standard_grievance(db, citizen_id=citizen_b.user_id)
        db.add(
            GrievanceStatusHistory(
                grievance_id=g_b.grievance_id,
                from_status=None,
                to_status=GrievanceStatus.SUBMITTED.value,
                actor_type=HistoryActorType.CITIZEN.value,
                actor_user_id=citizen_b.user_id,
                citizen_summary="Grievance submitted.",
                internal_note=None,
                outcome_summary=None,
                outcome_actor=None,
                outcome_at=None,
                created_at=g_b.created_at,
            )
        )
        db.commit()
        adm_b1_id = admin_b1.user_id
        adm_b2_id = admin_b2.user_id
        off_b_id = officer_b.user_id
        gid_b = g_b.grievance_id

    barrier_b = threading.Barrier(2, timeout=8)

    def _assign_target_worker() -> str:
        with runtime_sf() as wdb:
            adm_obj = wdb.get(User, adm_b1_id)
            assert adm_obj is not None
            barrier_b.wait()
            admin_assign_grievance(
                wdb,
                acting_admin=adm_obj,
                grievance_id=gid_b,
                payload=AdminAssignGrievanceRequest(
                    officer_user_id=off_b_id,
                    assignment_reason="Race against officer deactivation",
                ),
            )
            return "assigned"

    def _deactivate_target_worker() -> str:
        with runtime_sf() as wdb:
            adm_obj = wdb.get(User, adm_b2_id)
            assert adm_obj is not None
            barrier_b.wait()
            admin_update_user(
                wdb,
                acting_admin=adm_obj,
                target_user_id=off_b_id,
                payload=AdminUpdateUserRequest(is_active=False),
            )
            return "deactivated"

    results_b = _run_two_workers(
        _assign_target_worker,
        _deactivate_target_worker,
        barrier=barrier_b,
    )
    assign_res, deact_res = results_b
    assert deact_res == ("ok", "deactivated"), deact_res

    with runtime_sf() as db:
        persisted_off = db.get(User, off_b_id)
        persisted_gb = db.get(Grievance, gid_b)
        assert persisted_off is not None and persisted_gb is not None
        assert persisted_off.is_active is False
        assert persisted_off.token_version == 2

        active_left = list(
            db.scalars(
                select(GrievanceAssignment).where(
                    GrievanceAssignment.grievance_id == gid_b,
                    GrievanceAssignment.is_active.is_(True),
                )
            ).all()
        )
        assert len(active_left) == 0

        all_assigns_b = list(
            db.scalars(
                select(GrievanceAssignment).where(GrievanceAssignment.grievance_id == gid_b)
            ).all()
        )
        if assign_res[0] == "ok":
            # Assign won first -> deactivation hook atomically terminated assignment & returned grievance to review
            assert persisted_gb.status == GrievanceStatus.UNDER_HUMAN_REVIEW.value
            assert len(all_assigns_b) == 1
            assert all_assigns_b[0].is_active is False
            assert all_assigns_b[0].ended_reason == AssignmentEndedReason.OFFICER_DEACTIVATED.value
            revoked_cnt = int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.action == AuditAction.GRIEVANCE_ASSIGNMENT_REVOKED.value,
                        AuditLog.resource_id == gid_b,
                    )
                )
                or 0
            )
            assert revoked_cnt == 1
        else:
            # Deactivation won first -> assign rejected inactive officer cleanly with 422 + FAILURE audit
            err_exc = assign_res[1]
            assert isinstance(err_exc, HTTPException)
            assert err_exc.status_code == 422
            assert persisted_gb.status == GrievanceStatus.SUBMITTED.value
            assert len(all_assigns_b) == 0
            fail_assign_audits = list(
                db.scalars(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.GRIEVANCE_ASSIGNED.value,
                        AuditLog.resource_id == gid_b,
                        AuditLog.outcome == AuditOutcome.FAILURE.value,
                    )
                ).all()
            )
            assert len(fail_assign_audits) == 1
            assert fail_assign_audits[0].metadata_json["outcome_reason"] == "inactive_or_non_officer"


def test_pg_concurrent_grievance_lifecycle_transitions(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 7: Verify PG FOR UPDATE prevents conflicting concurrent lifecycle transitions."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Scenario A: Officer RESOLVED vs Admin REJECT concurrently on the same ASSIGNED grievance
    with runtime_sf() as db:
        citizen, officer, admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        g_a = _create_standard_grievance(db, citizen_id=citizen.user_id)
        g_a.status = GrievanceStatus.ASSIGNED.value
        past_assigned = utc_now() - timedelta(minutes=5)
        assign_a = GrievanceAssignment(
            grievance_id=g_a.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Assigned before concurrent transition race",
            is_active=True,
            assigned_at=past_assigned,
        )
        h1 = GrievanceStatusHistory(
            grievance_id=g_a.grievance_id,
            from_status=None,
            to_status=GrievanceStatus.SUBMITTED.value,
            actor_type=HistoryActorType.CITIZEN.value,
            actor_user_id=citizen.user_id,
            citizen_summary="Grievance submitted.",
            internal_note=None,
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=g_a.created_at - timedelta(minutes=6),
        )
        h2 = GrievanceStatusHistory(
            grievance_id=g_a.grievance_id,
            from_status=GrievanceStatus.SUBMITTED.value,
            to_status=GrievanceStatus.ASSIGNED.value,
            actor_type=HistoryActorType.ADMIN.value,
            actor_user_id=admin.user_id,
            citizen_summary="Assigned to officer.",
            internal_note="Initial assignment.",
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=past_assigned,
        )
        db.add_all([assign_a, h1, h2])
        db.commit()
        off_id = officer.user_id
        adm_id = admin.user_id
        cit_id = citizen.user_id
        gid_a = g_a.grievance_id
        assign_a_id = assign_a.assignment_id

    barrier_a = threading.Barrier(2, timeout=8)

    def _officer_resolve_worker() -> str:
        with runtime_sf() as wdb:
            off_obj = wdb.get(User, off_id)
            assert off_obj is not None
            barrier_a.wait()
            g_out, _, _ = officer_transition_grievance(
                wdb,
                officer=off_obj,
                grievance_id=gid_a,
                payload=OfficerTransitionRequest(
                    target_status=OfficerTransitionAction.RESOLVED,
                    resolution_summary="Resolved by officer in race.",
                ),
            )
            return g_out.status

    def _admin_reject_worker() -> str:
        with runtime_sf() as wdb:
            adm_obj = wdb.get(User, adm_id)
            assert adm_obj is not None
            barrier_a.wait()
            g_out, _, _ = admin_adjudicate_grievance(
                wdb,
                acting_admin=adm_obj,
                grievance_id=gid_a,
                payload=AdminAdjudicateRequest(
                    action=AdminAdjudicateAction.REJECT,
                    citizen_summary="Rejected by admin in race.",
                    rejection_reason="Invalid or duplicate claim.",
                ),
            )
            return g_out.status

    res_off, res_adm = _run_two_workers(
        _officer_resolve_worker,
        _admin_reject_worker,
        barrier=barrier_a,
    )
    ok_count = int(res_off[0] == "ok") + int(res_adm[0] == "ok")
    assert ok_count == 1, (res_off, res_adm)

    with runtime_sf() as db:
        persisted_ga = db.get(Grievance, gid_a)
        persisted_aa = db.get(GrievanceAssignment, assign_a_id)
        assert persisted_ga is not None and persisted_aa is not None
        assert persisted_aa.is_active is False
        hist_a = list(
            db.scalars(
                select(GrievanceStatusHistory)
                .where(GrievanceStatusHistory.grievance_id == gid_a)
                .order_by(GrievanceStatusHistory.created_at.asc(), GrievanceStatusHistory.history_id.asc())
            ).all()
        )
        assert len(hist_a) == 3

        if res_off[0] == "ok":
            assert persisted_ga.status == GrievanceStatus.RESOLVED.value
            assert persisted_ga.resolution_actor == ResolutionActor.HUMAN_OFFICER.value
            assert persisted_ga.resolved_at is not None
            assert persisted_aa.ended_reason == AssignmentEndedReason.RESOLVED.value
            assert hist_a[-1].to_status == GrievanceStatus.RESOLVED.value
            assert isinstance(res_adm[1], HTTPException) and res_adm[1].status_code == 409
            adm_fail = db.scalar(
                select(AuditLog).where(
                    AuditLog.resource_id == gid_a,
                    AuditLog.action == AuditAction.GRIEVANCE_ADJUDICATED.value,
                    AuditLog.outcome == AuditOutcome.FAILURE.value,
                )
            )
            assert adm_fail is not None
            assert adm_fail.metadata_json["outcome_reason"] == "invalid_status_transition"
        else:
            assert persisted_ga.status == GrievanceStatus.REJECTED.value
            assert persisted_ga.resolution_actor == ResolutionActor.ADMIN_SUPERVISOR.value
            assert persisted_ga.resolved_at is None
            assert persisted_aa.ended_reason == AssignmentEndedReason.REJECTED.value
            assert hist_a[-1].to_status == GrievanceStatus.REJECTED.value
            assert isinstance(res_off[1], HTTPException) and res_off[1].status_code == 404
            off_denied = db.scalar(
                select(AuditLog).where(
                    AuditLog.resource_id == gid_a,
                    AuditLog.action == AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                    AuditLog.outcome == AuditOutcome.DENIED.value,
                )
            )
            assert off_denied is not None
            assert (
                off_denied.metadata_json["outcome_reason"]
                == "grievance_not_assigned_or_ineligible"
            )

    # Scenario B: Citizen CONFIRM vs DISPUTE concurrently on RESOLVED grievance
    with runtime_sf() as db:
        g_b = _create_standard_grievance(db, citizen_id=cit_id)
        now = utc_now()
        g_b.status = GrievanceStatus.RESOLVED.value
        g_b.resolution_summary = "Pothole repaired."
        g_b.resolution_actor = ResolutionActor.HUMAN_OFFICER.value
        g_b.resolved_at = now - timedelta(minutes=1)
        db.add(
            GrievanceStatusHistory(
                grievance_id=g_b.grievance_id,
                from_status=GrievanceStatus.ASSIGNED.value,
                to_status=GrievanceStatus.RESOLVED.value,
                actor_type=HistoryActorType.OFFICER.value,
                actor_user_id=off_id,
                citizen_summary="Marked resolved.",
                internal_note=None,
                outcome_summary="Pothole repaired.",
                outcome_actor=ResolutionActor.HUMAN_OFFICER.value,
                outcome_at=g_b.resolved_at,
                created_at=g_b.resolved_at,
            )
        )
        db.commit()
        gid_b = g_b.grievance_id

    barrier_b = threading.Barrier(2, timeout=8)

    def _confirm_worker() -> str:
        with runtime_sf() as wdb:
            cit_obj = wdb.get(User, cit_id)
            assert cit_obj is not None
            barrier_b.wait()
            out = citizen_confirm_resolution(
                wdb,
                citizen=cit_obj,
                grievance_id=gid_b,
                payload=CitizenConfirmResolutionRequest(citizen_summary="Satisfied with fix."),
            )
            return out.status

    def _dispute_worker() -> str:
        with runtime_sf() as wdb:
            cit_obj = wdb.get(User, cit_id)
            assert cit_obj is not None
            barrier_b.wait()
            out = citizen_dispute_grievance(
                wdb,
                citizen=cit_obj,
                grievance_id=gid_b,
                payload=CitizenDisputeRequest(reason="Issue persists after rain."),
            )
            return out.status

    res_conf, res_disp = _run_two_workers(
        _confirm_worker,
        _dispute_worker,
        barrier=barrier_b,
    )
    assert (int(res_conf[0] == "ok") + int(res_disp[0] == "ok")) == 1, (res_conf, res_disp)

    with runtime_sf() as db:
        persisted_gb = db.get(Grievance, gid_b)
        assert persisted_gb is not None
        assert persisted_gb.reopened_count == 0
        hist_b = list(
            db.scalars(
                select(GrievanceStatusHistory)
                .where(GrievanceStatusHistory.grievance_id == gid_b)
                .order_by(GrievanceStatusHistory.created_at.asc(), GrievanceStatusHistory.history_id.asc())
            ).all()
        )
        assert len(hist_b) == 2

        if res_conf[0] == "ok":
            assert persisted_gb.status == GrievanceStatus.CLOSED.value
            assert persisted_gb.closed_at is not None
            assert hist_b[-1].to_status == GrievanceStatus.CLOSED.value
            assert isinstance(res_disp[1], HTTPException) and res_disp[1].status_code == 409
        else:
            assert persisted_gb.status == GrievanceStatus.DISPUTED.value
            assert persisted_gb.closed_at is None
            assert hist_b[-1].to_status == GrievanceStatus.DISPUTED.value
            assert isinstance(res_conf[1], HTTPException) and res_conf[1].status_code == 409

    # Scenario C: Two distinct admins race REOPEN on a DISPUTED grievance -> reopened_count increments once
    with runtime_sf() as db:
        admin2_c = User(
            email=f"admin2-c-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Second Reopen Admin",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add(admin2_c)
        g_c = _create_standard_grievance(db, citizen_id=cit_id)
        g_c.status = GrievanceStatus.DISPUTED.value
        g_c.resolution_summary = "Original resolution."
        g_c.resolution_actor = ResolutionActor.HUMAN_OFFICER.value
        g_c.resolved_at = utc_now() - timedelta(minutes=2)
        db.commit()
        adm2_c_id = admin2_c.user_id
        gid_c = g_c.grievance_id

    barrier_c = threading.Barrier(2, timeout=8)

    def _reopen_worker(which_admin_id: str) -> int:
        with runtime_sf() as wdb:
            adm_obj = wdb.get(User, which_admin_id)
            assert adm_obj is not None
            barrier_c.wait()
            g_out, _, _ = admin_adjudicate_grievance(
                wdb,
                acting_admin=adm_obj,
                grievance_id=gid_c,
                payload=AdminAdjudicateRequest(
                    action=AdminAdjudicateAction.REOPEN,
                    citizen_summary="Reopened by supervisor.",
                ),
            )
            return g_out.reopened_count

    r1, r2 = _run_two_workers(
        lambda: _reopen_worker(adm_id),
        lambda: _reopen_worker(adm2_c_id),
        barrier=barrier_c,
    )
    assert (int(r1[0] == "ok") + int(r2[0] == "ok")) == 1, (r1, r2)
    loser = r2[1] if r1[0] == "ok" else r1[1]
    assert isinstance(loser, HTTPException) and loser.status_code == 409
    with runtime_sf() as db:
        persisted_gc = db.get(Grievance, gid_c)
        assert persisted_gc is not None
        assert persisted_gc.status == GrievanceStatus.REOPENED.value
        assert persisted_gc.reopened_count == 1
        assert persisted_gc.resolution_summary is None
        assert persisted_gc.resolved_at is None


def test_pg_concurrent_idempotency_unique_index_race(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 8: Verify real PostgreSQL unique-index idempotency race recovery (replay & 409)."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    with runtime_sf() as db:
        citizen, _, _ = _seed_citizen_and_officer(db, password_hash=pw_hash)
        db.commit()
        cit_id = citizen.user_id

    # Scenario A: Identical payload, same citizen, same Idempotency-Key.
    # Synchronize BOTH threads right after real _find_by_citizen_idempotency_key() returned None,
    # forcing genuine PostgreSQL uq_grievances_citizen_idempotency_key (23505) contention.
    idem_key_a = f"pg-race-same-{uuid.uuid4().hex}"
    payload_a = GrievanceCreateRequest(
        category_id="C001",
        title="Concurrent identical grievance title",
        complaint_text="Detailed complaint text for identical concurrent idempotency race.",
        input_language=GrievanceLanguage.EN,
        broad_location_taluka="Nanded",
        broad_location_locality="Vazirabad",
        confirm_submission=True,
    )

    real_get_policy = grievance_service_mod.get_category_policy
    barrier_a = threading.Barrier(2, timeout=8)

    def _sync_get_policy_a(db_sess: Session, cat_id: str):
        barrier_a.wait()
        return real_get_policy(db_sess, cat_id)

    def _submit_same_worker() -> tuple[str, bool]:
        with runtime_sf() as wdb:
            cit_obj = wdb.get(User, cit_id)
            assert cit_obj is not None
            g_out, is_replay = submit_grievance(
                wdb,
                citizen=cit_obj,
                idempotency_key=idem_key_a,
                payload=payload_a,
            )
            return g_out.grievance_id, is_replay

    with monkeypatch.context() as mp:
        mp.setattr(grievance_service_mod, "get_category_policy", _sync_get_policy_a)
        res_a1, res_a2 = _run_two_workers(
            _submit_same_worker,
            _submit_same_worker,
            barrier=barrier_a,
        )

    assert res_a1[0] == "ok" and res_a2[0] == "ok", (res_a1, res_a2)
    gid_a1, replay_1 = res_a1[1]  # type: ignore[misc]
    gid_a2, replay_2 = res_a2[1]  # type: ignore[misc]
    assert gid_a1 == gid_a2
    assert sorted([replay_1, replay_2]) == [False, True]

    with runtime_sf() as db:
        g_rows = list(
            db.scalars(
                select(Grievance).where(
                    Grievance.citizen_user_id == cit_id,
                    Grievance.idempotency_key == idem_key_a,
                )
            ).all()
        )
        assert len(g_rows) == 1
        assert (
            int(
                db.scalar(
                    select(func.count(GrievanceStatusHistory.history_id)).where(
                        GrievanceStatusHistory.grievance_id == gid_a1
                    )
                )
                or 0
            )
            == 1
        )
        submit_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.resource_id == gid_a1,
                    AuditLog.action == AuditAction.GRIEVANCE_SUBMITTED.value,
                )
            ).all()
        )
        assert len(submit_audits) == 1
        assert submit_audits[0].outcome == AuditOutcome.SUCCESS.value

    # Scenario B: Different payload, same citizen, same Idempotency-Key -> 1 succeeds, 1 raises 409
    idem_key_b = f"pg-race-diff-{uuid.uuid4().hex}"
    payload_b1 = GrievanceCreateRequest(
        category_id="C001",
        title="Concurrent conflicting grievance alpha",
        complaint_text="Detailed complaint text for alpha branch of conflicting idempotency race.",
        input_language=GrievanceLanguage.EN,
        broad_location_taluka="Nanded",
        broad_location_locality="Vazirabad",
        confirm_submission=True,
    )
    payload_b2 = GrievanceCreateRequest(
        category_id="C001",
        title="Concurrent conflicting grievance beta",
        complaint_text="Detailed complaint text for beta branch of conflicting idempotency race.",
        input_language=GrievanceLanguage.EN,
        broad_location_taluka="Nanded",
        broad_location_locality="Taroda",
        confirm_submission=True,
    )

    barrier_b = threading.Barrier(2, timeout=8)

    def _sync_get_policy_b(db_sess: Session, cat_id: str):
        barrier_b.wait()
        return real_get_policy(db_sess, cat_id)

    def _submit_diff_worker(pl: GrievanceCreateRequest) -> tuple[str, bool]:
        with runtime_sf() as wdb:
            cit_obj = wdb.get(User, cit_id)
            assert cit_obj is not None
            g_out, is_replay = submit_grievance(
                wdb,
                citizen=cit_obj,
                idempotency_key=idem_key_b,
                payload=pl,
            )
            return g_out.grievance_id, is_replay

    with monkeypatch.context() as mp:
        mp.setattr(grievance_service_mod, "get_category_policy", _sync_get_policy_b)
        res_b1, res_b2 = _run_two_workers(
            lambda: _submit_diff_worker(payload_b1),
            lambda: _submit_diff_worker(payload_b2),
            barrier=barrier_b,
        )

    assert (int(res_b1[0] == "ok") + int(res_b2[0] == "ok")) == 1, (res_b1, res_b2)
    win_val = res_b1[1] if res_b1[0] == "ok" else res_b2[1]
    lose_exc = res_b2[1] if res_b1[0] == "ok" else res_b1[1]
    assert win_val[1] is False  # type: ignore[index]
    assert isinstance(lose_exc, HTTPException) and lose_exc.status_code == 409

    with runtime_sf() as db:
        g_rows_b = list(
            db.scalars(
                select(Grievance).where(
                    Grievance.citizen_user_id == cit_id,
                    Grievance.idempotency_key == idem_key_b,
                )
            ).all()
        )
        assert len(g_rows_b) == 1
        win_gid = g_rows_b[0].grievance_id
        assert (
            int(
                db.scalar(
                    select(func.count(GrievanceStatusHistory.history_id)).where(
                        GrievanceStatusHistory.grievance_id == win_gid
                    )
                )
                or 0
            )
            == 1
        )
        conflict_audits = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.GRIEVANCE_IDEMPOTENCY_CONFLICT.value,
                    AuditLog.actor_user_id == cit_id,
                )
            ).all()
        )
        assert len(conflict_audits) == 1
        assert conflict_audits[0].outcome == AuditOutcome.DENIED.value
        assert conflict_audits[0].metadata_json["outcome_reason"] == "payload_mismatch_409"


def _wait_for_pg_lock_waiter(runtime_engine: Engine, *, pid: int, timeout_s: float = 5.0) -> None:
    """Poll pg_locks until the target PostgreSQL backend PID is actively waiting on a lock."""
    deadline = time.monotonic() + timeout_s
    with runtime_engine.connect() as conn:
        while time.monotonic() < deadline:
            waiting = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM pg_locks WHERE pid = :pid AND granted IS FALSE"),
                    {"pid": pid},
                ).scalar_one()
            )
            conn.rollback()
            if waiting >= 1:
                return
            time.sleep(0.02)
        all_waiting = (
            conn.execute(
                text(
                    "SELECT pid, locktype, mode, granted FROM pg_locks WHERE granted IS FALSE"
                )
            )
            .mappings()
            .all()
        )
        conn.rollback()
    raise AssertionError(
        f"PostgreSQL backend PID {pid} never entered lock wait within {timeout_s}s. "
        f"Current ungranted locks: {[dict(r) for r in all_waiting]}"
    )


def _track_thread_lock_users_pid(
    real_lock_users,
    *,
    target_ident_box: list[int],
    pid_box: list[int],
    pid_ready: threading.Event,
):
    """Record the exact live PG transaction PID for target thread right before _lock_users."""

    def _wrapper(db_sess: Session, user_ids: list[str]):
        if target_ident_box and threading.get_ident() == target_ident_box[0]:
            pid = int(db_sess.execute(text("SELECT pg_backend_pid()")).scalar_one())
            pid_box.append(pid)
            pid_ready.set()
        return real_lock_users(db_sess, user_ids)

    return _wrapper


def test_pg_protected_read_toctou_and_access_revocation_races(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 9: Verify real PG row-lock blocking on protected read vs revocation and reassignment."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Scenario A: Session B holds real FOR UPDATE lock on officer user row, revokes clearance;
    # Session A genuinely blocks on _lock_users() in PG, wakes on commit, observes token_version=2 -> 401.
    with runtime_sf() as db:
        citizen = User(
            email=f"cit-9a-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Citizen 9A",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_a = User(
            email=f"off-9a-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Cleared D005 Officer",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        admin_a = User(
            email=f"adm-9a-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Admin 9A",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add_all([citizen, officer_a, admin_a])
        db.flush()
        g_a = _create_protected_grievance(db, citizen_id=citizen.user_id)
        assign_a = GrievanceAssignment(
            grievance_id=g_a.grievance_id,
            officer_user_id=officer_a.user_id,
            department_id="D005",
            assigned_by_user_id=admin_a.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Protected read vs revocation test",
            is_active=True,
            assigned_at=utc_now() - timedelta(minutes=2),
        )
        db.add(assign_a)
        db.commit()
        off_a_id = officer_a.user_id
        adm_a_id = admin_a.user_id
        gid_a = g_a.grievance_id
        assign_a_id = assign_a.assignment_id

    # Snapshot stale officer (token_version=1, can_handle_sensitive=True) as get_current_user saw pre-race
    with runtime_sf() as snap_db:
        stale_officer_a = snap_db.get(User, off_a_id)
        assert stale_officer_a is not None
        snap_db.expunge(stale_officer_a)

    b_locked_user = threading.Event()
    proceed_b_commit = threading.Event()
    b_ident_box: list[int] = []
    a_ident_box: list[int] = []
    a_pid_box: list[int] = []
    a_pid_ready = threading.Event()

    real_validate_role = auth_service_mod._validate_role_department_and_clearance
    real_lock_users = lifecycle_service_mod._lock_users

    def _pause_after_user_lock(*args, **kwargs):
        if b_ident_box and threading.get_ident() == b_ident_box[0]:
            b_locked_user.set()
            if not proceed_b_commit.wait(timeout=8):
                raise RuntimeError("Timed out waiting to commit revocation.")
        return real_validate_role(*args, **kwargs)

    b_outcome: list[tuple[str, object] | None] = [None]
    a_outcome: list[tuple[str, object] | None] = [None]

    def _thread_b_revoke() -> None:
        b_ident_box.append(threading.get_ident())
        try:
            with runtime_sf() as db_b:
                adm_obj = db_b.get(User, adm_a_id)
                assert adm_obj is not None
                updated = admin_update_user(
                    db_b,
                    acting_admin=adm_obj,
                    target_user_id=off_a_id,
                    payload=AdminUpdateUserRequest(can_handle_sensitive=False),
                )
                b_outcome[0] = ("ok", updated.token_version)
        except BaseException as exc:  # noqa: BLE001
            b_outcome[0] = ("err", exc)
            b_locked_user.set()

    def _thread_a_read() -> None:
        a_ident_box.append(threading.get_ident())
        try:
            with runtime_sf() as db_a:
                dto = get_officer_assigned_grievance_detail(
                    db_a,
                    officer=stale_officer_a,
                    grievance_id=gid_a,
                )
                a_outcome[0] = ("ok", dto)
        except BaseException as exc:  # noqa: BLE001
            a_outcome[0] = ("err", exc)
        finally:
            a_pid_ready.set()

    with monkeypatch.context() as mp:
        mp.setattr(auth_service_mod, "_validate_role_department_and_clearance", _pause_after_user_lock)
        mp.setattr(
            lifecycle_service_mod,
            "_lock_users",
            _track_thread_lock_users_pid(
                real_lock_users,
                target_ident_box=a_ident_box,
                pid_box=a_pid_box,
                pid_ready=a_pid_ready,
            ),
        )
        tb = threading.Thread(target=_thread_b_revoke, daemon=True)
        ta = threading.Thread(target=_thread_a_read, daemon=True)
        try:
            tb.start()
            assert b_locked_user.wait(timeout=8), "Thread B did not reach user lock."
            ta.start()
            assert a_pid_ready.wait(timeout=8), "Thread A did not enter locked read transaction."
            assert len(a_pid_box) == 1, f"Thread A failed before _lock_users: {a_outcome[0]}"
            _wait_for_pg_lock_waiter(runtime_engine, pid=a_pid_box[0])
        finally:
            proceed_b_commit.set()
            tb.join(timeout=10)
            ta.join(timeout=10)

    assert not tb.is_alive() and not ta.is_alive()
    assert b_outcome[0] == ("ok", 2), b_outcome[0]
    assert a_outcome[0] is not None and a_outcome[0][0] == "err"
    assert isinstance(a_outcome[0][1], HTTPException) and a_outcome[0][1].status_code == 401

    with runtime_sf() as db:
        persisted_off = db.get(User, off_a_id)
        persisted_ga = db.get(Grievance, gid_a)
        persisted_aa = db.get(GrievanceAssignment, assign_a_id)
        assert persisted_off is not None and persisted_off.can_handle_sensitive is False
        assert persisted_off.token_version == 2
        assert persisted_ga is not None and persisted_ga.status == GrievanceStatus.UNDER_HUMAN_REVIEW.value
        assert persisted_aa is not None and persisted_aa.is_active is False
        assert persisted_aa.ended_reason == AssignmentEndedReason.CLEARANCE_REVOKED.value
        assert (
            int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.action == AuditAction.PROTECTED_GRIEVANCE_ACCESSED.value,
                        AuditLog.resource_id == gid_a,
                    )
                )
                or 0
            )
            == 0
        )
        tok_rej = db.scalar(
            select(AuditLog).where(
                AuditLog.action == AuditAction.AUTH_TOKEN_REJECTED.value,
                AuditLog.actor_user_id == off_a_id,
            )
        )
        assert tok_rej is not None
        assert tok_rej.outcome == AuditOutcome.DENIED.value
        assert tok_rej.metadata_json["reason_code"] == "stale_token_version"

    # Scenario B: Session B reassigns protected grievance to Officer 2 while holding PG lock on grievance;
    # Session A (Officer 1) blocks on _lock_grievance(), wakes up, sees reassignment -> 404, 0 access audits.
    with runtime_sf() as db:
        citizen_b = User(
            email=f"cit-9b-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Citizen 9B",
            password_hash=pw_hash,
            role=UserRole.CITIZEN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer_b1 = User(
            email=f"off-9b1-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Officer 9B1",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        officer_b2 = User(
            email=f"off-9b2-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Officer 9B2",
            password_hash=pw_hash,
            role=UserRole.OFFICER.value,
            department_id="D005",
            can_handle_sensitive=True,
            is_active=True,
            token_version=1,
        )
        admin_b = User(
            email=f"adm-9b-{uuid.uuid4().hex[:10]}@example.invalid",
            full_name="Admin 9B",
            password_hash=pw_hash,
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add_all([citizen_b, officer_b1, officer_b2, admin_b])
        db.flush()
        g_b = _create_protected_grievance(db, citizen_id=citizen_b.user_id)
        assign_b1 = GrievanceAssignment(
            grievance_id=g_b.grievance_id,
            officer_user_id=officer_b1.user_id,
            department_id="D005",
            assigned_by_user_id=admin_b.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Protected read vs reassignment test",
            is_active=True,
            assigned_at=utc_now() - timedelta(minutes=2),
        )
        db.add(assign_b1)
        db.commit()
        off_b1_id = officer_b1.user_id
        off_b2_id = officer_b2.user_id
        adm_b_id = admin_b.user_id
        gid_b = g_b.grievance_id
        assign_b1_id = assign_b1.assignment_id

    with runtime_sf() as snap_db:
        stale_off_b1 = snap_db.get(User, off_b1_id)
        assert stale_off_b1 is not None
        snap_db.expunge(stale_off_b1)

    b_locked_grievance = threading.Event()
    proceed_b2_commit = threading.Event()
    b2_ident_box: list[int] = []
    a2_ident_box: list[int] = []
    a2_pid_box: list[int] = []
    a2_pid_ready = threading.Event()
    real_lock_active_assigns = lifecycle_service_mod._lock_active_assignments

    def _pause_after_grievance_lock(db_sess: Session, target_gid: str):
        if b2_ident_box and threading.get_ident() == b2_ident_box[0]:
            b_locked_grievance.set()
            if not proceed_b2_commit.wait(timeout=8):
                raise RuntimeError("Timed out waiting to commit reassignment.")
        return real_lock_active_assigns(db_sess, target_gid)

    b2_outcome: list[tuple[str, object] | None] = [None]
    a2_outcome: list[tuple[str, object] | None] = [None]

    def _thread_b_reassign() -> None:
        b2_ident_box.append(threading.get_ident())
        try:
            with runtime_sf() as db_b:
                adm_obj = db_b.get(User, adm_b_id)
                assert adm_obj is not None
                g_out, _, _ = admin_assign_grievance(
                    db_b,
                    acting_admin=adm_obj,
                    grievance_id=gid_b,
                    payload=AdminAssignGrievanceRequest(
                        officer_user_id=off_b2_id,
                        assignment_reason="Reassign during officer 1 protected read",
                    ),
                )
                b2_outcome[0] = ("ok", g_out.status)
        except BaseException as exc:  # noqa: BLE001
            b2_outcome[0] = ("err", exc)
            b_locked_grievance.set()

    def _thread_a_read_b() -> None:
        a2_ident_box.append(threading.get_ident())
        try:
            with runtime_sf() as db_a:
                dto = get_officer_assigned_grievance_detail(
                    db_a,
                    officer=stale_off_b1,
                    grievance_id=gid_b,
                )
                a2_outcome[0] = ("ok", dto)
        except BaseException as exc:  # noqa: BLE001
            a2_outcome[0] = ("err", exc)
        finally:
            a2_pid_ready.set()

    with monkeypatch.context() as mp:
        mp.setattr(lifecycle_service_mod, "_lock_active_assignments", _pause_after_grievance_lock)
        mp.setattr(
            lifecycle_service_mod,
            "_lock_users",
            _track_thread_lock_users_pid(
                real_lock_users,
                target_ident_box=a2_ident_box,
                pid_box=a2_pid_box,
                pid_ready=a2_pid_ready,
            ),
        )
        tb2 = threading.Thread(target=_thread_b_reassign, daemon=True)
        ta2 = threading.Thread(target=_thread_a_read_b, daemon=True)
        try:
            tb2.start()
            assert b_locked_grievance.wait(timeout=8), "Thread B did not reach grievance lock."
            ta2.start()
            assert a2_pid_ready.wait(timeout=8), "Thread A did not enter locked read transaction."
            assert len(a2_pid_box) == 1, f"Thread A failed before _lock_users: {a2_outcome[0]}"
            _wait_for_pg_lock_waiter(runtime_engine, pid=a2_pid_box[0])
        finally:
            proceed_b2_commit.set()
            tb2.join(timeout=10)
            ta2.join(timeout=10)

    assert not tb2.is_alive() and not ta2.is_alive()
    assert b2_outcome[0] == ("ok", GrievanceStatus.ASSIGNED.value), b2_outcome[0]
    assert a2_outcome[0] is not None and a2_outcome[0][0] == "err"
    assert isinstance(a2_outcome[0][1], HTTPException) and a2_outcome[0][1].status_code == 404

    with runtime_sf() as db:
        old_a = db.get(GrievanceAssignment, assign_b1_id)
        assert old_a is not None and old_a.is_active is False
        assert old_a.ended_reason == AssignmentEndedReason.REASSIGNED.value
        new_active = db.scalar(
            select(GrievanceAssignment).where(
                GrievanceAssignment.grievance_id == gid_b,
                GrievanceAssignment.is_active.is_(True),
            )
        )
        assert new_active is not None and new_active.officer_user_id == off_b2_id
        off1_check = db.get(User, off_b1_id)
        assert off1_check is not None and off1_check.token_version == 1
        assert (
            int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.action == AuditAction.PROTECTED_GRIEVANCE_ACCESSED.value,
                        AuditLog.resource_id == gid_b,
                    )
                )
                or 0
            )
            == 0
        )


def test_pg_fastapi_end_to_end_runtime_workflow(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 10: Verify full FastAPI HTTP workflow end-to-end using grs_app_runtime."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    cfg: ValidatedPgTestConfig = pg_clean_db["config"]  # type: ignore[assignment]

    with runtime_sf() as db:
        role_now = db.execute(text("SELECT current_user")).scalar_one()
        assert role_now == cfg.runtime_user
        bootstrap_admin_user(
            db,
            email="e2e-admin@example.invalid",
            full_name="PG E2E Admin",
            password="StrongAdminPassword!123",
        )

    monkeypatch.setattr(
        settings,
        "jwt_secret_key",
        "pg-e2e-integration-test-jwt-secret-key-32-chars-min",
    )
    monkeypatch.setattr(settings, "login_rate_limit_max_attempts", 100)
    monkeypatch.setattr(settings, "login_ip_rate_limit_max_attempts", 200)
    monkeypatch.setattr(settings, "register_rate_limit_max_attempts", 50)
    reset_rate_limiters()

    def _override_runtime_get_db():
        with runtime_sf() as sess:
            yield sess

    prev_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_runtime_get_db
    try:
        client = TestClient(app)

        # 1. Register & login citizen; check server-generated X-Request-ID overrides spoofed header
        cit_email = f"e2e-cit-{uuid.uuid4().hex[:8]}@example.invalid"
        reg_resp = client.post(
            "/api/v1/auth/register",
            headers={"X-Request-ID": "spoofed-client-id\r\nbad"},
            json={
                "email": cit_email,
                "full_name": "E2E Citizen",
                "password": "CitizenPassword!123",
            },
        )
        assert reg_resp.status_code == 201, reg_resp.text
        cit_id = reg_resp.json()["user_id"]
        reg_corr = reg_resp.headers["X-Request-ID"]
        assert reg_corr != "spoofed-client-id\r\nbad"
        assert str(uuid.UUID(reg_corr)) == reg_corr

        cit_login = client.post(
            "/api/v1/auth/login",
            json={"email": cit_email, "password": "CitizenPassword!123"},
        )
        assert cit_login.status_code == 200, cit_login.text
        cit_headers = {"Authorization": f"Bearer {cit_login.json()['access_token']}"}

        # 2. Admin login & provision two cleared D005 officers (C010 is D005 protected)
        adm_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-admin@example.invalid", "password": "StrongAdminPassword!123"},
        )
        assert adm_login.status_code == 200, adm_login.text
        adm_headers = {"Authorization": f"Bearer {adm_login.json()['access_token']}"}

        off1_email = f"e2e-off1-{uuid.uuid4().hex[:8]}@example.invalid"
        off2_email = f"e2e-off2-{uuid.uuid4().hex[:8]}@example.invalid"
        off1_resp = client.post(
            "/api/v1/admin/users",
            headers=adm_headers,
            json={
                "email": off1_email,
                "full_name": "E2E D005 Officer One",
                "password": "OfficerPassword!123",
                "role": "OFFICER",
                "department_id": "D005",
                "can_handle_sensitive": True,
            },
        )
        assert off1_resp.status_code == 201, off1_resp.text
        off1_id = off1_resp.json()["user_id"]

        off2_resp = client.post(
            "/api/v1/admin/users",
            headers=adm_headers,
            json={
                "email": off2_email,
                "full_name": "E2E D005 Officer Two",
                "password": "OfficerPassword!123",
                "role": "OFFICER",
                "department_id": "D005",
                "can_handle_sensitive": True,
            },
        )
        assert off2_resp.status_code == 201, off2_resp.text
        off2_id = off2_resp.json()["user_id"]

        off1_login = client.post(
            "/api/v1/auth/login",
            json={"email": off1_email, "password": "OfficerPassword!123"},
        )
        off2_login = client.post(
            "/api/v1/auth/login",
            json={"email": off2_email, "password": "OfficerPassword!123"},
        )
        assert off1_login.status_code == 200 and off2_login.status_code == 200
        off1_headers = {"Authorization": f"Bearer {off1_login.json()['access_token']}"}
        off2_headers = {"Authorization": f"Bearer {off2_login.json()['access_token']}"}

        # 3. RBAC denial audited with matching X-Request-ID
        rbac_resp = client.get("/api/v1/admin/audit-logs", headers=cit_headers)
        assert rbac_resp.status_code == 403
        rbac_corr = rbac_resp.headers["X-Request-ID"]

        # 4. Protected C010 grievance submit + idempotent replay
        prot_payload = {
            "category_id": "C010",
            "title": "Exposed high-voltage transformer wire",
            "complaint_text": "Exposed live cable next to primary school gate in sector 4.",
            "input_language": "en",
            "broad_location_taluka": "Nanded",
            "broad_location_locality": "Vazirabad",
            "confirm_submission": True,
        }
        sub_resp = client.post(
            "/api/v1/grievances",
            headers={**cit_headers, "Idempotency-Key": "pg-e2e-prot-1"},
            json=prot_payload,
        )
        assert sub_resp.status_code == 201, sub_resp.text
        gid_prot = sub_resp.json()["grievance_id"]
        sub_corr = sub_resp.headers["X-Request-ID"]
        assert sub_resp.json()["status"] == GrievanceStatus.UNDER_HUMAN_REVIEW.value

        replay_resp = client.post(
            "/api/v1/grievances",
            headers={**cit_headers, "Idempotency-Key": "  pg-e2e-prot-1  "},
            json={
                **prot_payload,
                "title": f"  {prot_payload['title']}  ",
                "input_language": "EN",
            },
        )
        assert replay_resp.status_code == 200
        assert replay_resp.headers.get("X-Idempotent-Replay") == "true"
        assert replay_resp.json()["grievance_id"] == gid_prot

        # 5. Admin list (masked & no complaint_text) + assign Officer 1
        adm_list = client.get("/api/v1/admin/grievances", headers=adm_headers)
        assert adm_list.status_code == 200
        list_item = next(i for i in adm_list.json()["items"] if i["grievance_id"] == gid_prot)
        assert list_item["citizen_user_id"] is None
        assert "complaint_text" not in list_item

        assign1_resp = client.post(
            f"/api/v1/admin/grievances/{gid_prot}/assign",
            headers=adm_headers,
            json={"officer_user_id": off1_id, "assignment_reason": "Assign cleared officer 1"},
        )
        assert assign1_resp.status_code == 200, assign1_resp.text
        assert assign1_resp.json()["status"] == GrievanceStatus.ASSIGNED.value
        assert assign1_resp.json()["citizen_user_id"] is None

        # 6. Officer 1 detail (creates PROTECTED_GRIEVANCE_ACCESSED audit + masks citizen), progress, resolve
        off_detail = client.get(f"/api/v1/officer/grievances/{gid_prot}", headers=off1_headers)
        assert off_detail.status_code == 200, off_detail.text
        off_read_corr = off_detail.headers["X-Request-ID"]
        assert off_detail.json()["citizen_user_id"] is None
        assert "Exposed live cable" in off_detail.json()["complaint_text"]

        assert (
            client.post(
                f"/api/v1/officer/grievances/{gid_prot}/transition",
                headers=off1_headers,
                json={"target_status": "IN_PROGRESS", "citizen_summary": "Field inspection started."},
            ).status_code
            == 200
        )
        res_resp = client.post(
            f"/api/v1/officer/grievances/{gid_prot}/transition",
            headers=off1_headers,
            json={
                "target_status": "RESOLVED",
                "resolution_summary": "Insulated and repaired feeder cable.",
            },
        )
        assert res_resp.status_code == 200, res_resp.text
        assert res_resp.json()["status"] == GrievanceStatus.RESOLVED.value

        # 7. Citizen disputes -> Admin reopens -> reassigns Officer 2 -> Admin rejects
        disp_resp = client.post(
            f"/api/v1/grievances/{gid_prot}/dispute",
            headers=cit_headers,
            json={"reason": "Sparking still visible at junction box."},
        )
        assert disp_resp.status_code == 200, disp_resp.text
        assert disp_resp.json()["status"] == GrievanceStatus.DISPUTED.value

        reopen_resp = client.post(
            f"/api/v1/admin/grievances/{gid_prot}/adjudicate",
            headers=adm_headers,
            json={
                "action": "REOPEN",
                "citizen_summary": "Reopened for second field verification.",
                "internal_note": "Supervisor requested second check.",
            },
        )
        assert reopen_resp.status_code == 200, reopen_resp.text
        assert reopen_resp.json()["status"] == GrievanceStatus.REOPENED.value
        assert reopen_resp.json()["reopened_count"] == 1

        assign2_resp = client.post(
            f"/api/v1/admin/grievances/{gid_prot}/assign",
            headers=adm_headers,
            json={"officer_user_id": off2_id, "assignment_reason": "Assign officer 2 after reopen"},
        )
        assert assign2_resp.status_code == 200, assign2_resp.text

        rej_resp = client.post(
            f"/api/v1/admin/grievances/{gid_prot}/adjudicate",
            headers=adm_headers,
            json={
                "action": "REJECT",
                "citizen_summary": "Closed as non-municipal private meter circuit.",
                "rejection_reason": "Inspection confirmed private consumer wiring fault.",
            },
        )
        assert rej_resp.status_code == 200, rej_resp.text
        assert rej_resp.json()["status"] == GrievanceStatus.REJECTED.value
        assert rej_resp.json()["closed_at"] is None

        # 8. Standard C001 grievance full confirmation -> CLOSED path
        std_sub = client.post(
            "/api/v1/grievances",
            headers={**cit_headers, "Idempotency-Key": "pg-e2e-std-1"},
            json={
                "category_id": "C001",
                "title": "Road pothole at civic center",
                "complaint_text": "Deep pothole obstructing traffic near civic center exit.",
                "input_language": "en",
                "broad_location_taluka": "Nanded",
                "broad_location_locality": "Taroda",
                "confirm_submission": True,
            },
        )
        assert std_sub.status_code == 201
        gid_std = std_sub.json()["grievance_id"]

        off_d001_resp = client.post(
            "/api/v1/admin/users",
            headers=adm_headers,
            json={
                "email": f"e2e-d001-{uuid.uuid4().hex[:8]}@example.invalid",
                "full_name": "E2E D001 Officer",
                "password": "OfficerPassword!123",
                "role": "OFFICER",
                "department_id": "D001",
                "can_handle_sensitive": False,
            },
        )
        assert off_d001_resp.status_code == 201
        off_d001_id = off_d001_resp.json()["user_id"]
        off_d001_login = client.post(
            "/api/v1/auth/login",
            json={"email": off_d001_resp.json()["email"], "password": "OfficerPassword!123"},
        )
        assert off_d001_login.status_code == 200
        off_d001_headers = {"Authorization": f"Bearer {off_d001_login.json()['access_token']}"}

        assert (
            client.post(
                f"/api/v1/admin/grievances/{gid_std}/assign",
                headers=adm_headers,
                json={"officer_user_id": off_d001_id, "assignment_reason": "Standard D001 assign"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/officer/grievances/{gid_std}/transition",
                headers=off_d001_headers,
                json={"target_status": "RESOLVED", "resolution_summary": "Pothole resurfaced."},
            ).status_code
            == 200
        )
        confirm_resp = client.post(
            f"/api/v1/grievances/{gid_std}/confirm-resolution",
            headers=cit_headers,
            json={"citizen_summary": "Confirmed repaired."},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == GrievanceStatus.CLOSED.value

        # 9. Revoke Officer 2 clearance -> old JWT rejected with 401 & AUTH_TOKEN_REJECTED audit
        revoke_resp = client.patch(
            f"/api/v1/admin/users/{off2_id}",
            headers=adm_headers,
            json={"can_handle_sensitive": False},
        )
        assert revoke_resp.status_code == 200
        stale_resp = client.get(f"/api/v1/officer/grievances/{gid_prot}", headers=off2_headers)
        assert stale_resp.status_code == 401

        # 10. Admin audit-logs retrieval: verify correlation IDs, identity masking, and oracle protection
        audit_prot_resp = client.get(
            f"/api/v1/admin/audit-logs?resource_id={gid_prot}",
            headers=adm_headers,
        )
        assert audit_prot_resp.status_code == 200, audit_prot_resp.text
        prot_audits = audit_prot_resp.json()["items"]
        assert any(
            a["action"] == AuditAction.GRIEVANCE_SUBMITTED.value
            and a["correlation_id"] == sub_corr
            and a["is_identity_protected"] is True
            and a["actor_user_id"] is None
            for a in prot_audits
        )
        assert any(
            a["action"] == AuditAction.PROTECTED_GRIEVANCE_ACCESSED.value
            and a["correlation_id"] == off_read_corr
            for a in prot_audits
        )

        # Oracle check: actor_user_id filter must omit identity-protected citizen events
        oracle_resp = client.get(
            f"/api/v1/admin/audit-logs?actor_user_id={cit_id}",
            headers=adm_headers,
        )
        assert oracle_resp.status_code == 200
        oracle_actions = {
            (a["action"], a["resource_id"]) for a in oracle_resp.json()["items"]
        }
        assert (AuditAction.GRIEVANCE_SUBMITTED.value, gid_prot) not in oracle_actions
        assert (AuditAction.GRIEVANCE_DISPUTED.value, gid_prot) not in oracle_actions
        assert (AuditAction.GRIEVANCE_SUBMITTED.value, gid_std) in oracle_actions
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_db] = prev_override
        else:
            app.dependency_overrides.pop(get_db, None)
        dispose_cached_engines()
        reset_rate_limiters()

    # Verify PostgreSQL persisted state cleanly via runtime_sf
    with runtime_sf() as db:
        cit_row = db.get(User, cit_id)
        assert cit_row is not None and cit_row.last_login_at is not None
        off2_row = db.get(User, off2_id)
        assert off2_row is not None and off2_row.can_handle_sensitive is False and off2_row.token_version == 2
        assert (
            db.scalar(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.AUTH_CITIZEN_REGISTERED.value,
                    AuditLog.correlation_id == reg_corr,
                )
            )
            is not None
        )
        assert (
            db.scalar(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.RBAC_ACCESS_DENIED.value,
                    AuditLog.correlation_id == rbac_corr,
                )
            )
            is not None
        )
        assert (
            db.scalar(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.AUTH_TOKEN_REJECTED.value,
                    AuditLog.actor_user_id == off2_id,
                )
            )
            is not None
        )


def test_pg_admin_update_user_integrity_error_rollback_and_failure_audit(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 11 (Fix 1): Real PG IntegrityError in admin_update_user rolls back and audits db_error."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    # Active assignment has assigned_at in the future -> deactivation hits PG active_ended_consistency (23514)
    with runtime_sf() as db:
        citizen, officer, admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        grievance = _create_standard_grievance(db, citizen_id=citizen.user_id)
        grievance.status = GrievanceStatus.ASSIGNED.value
        assignment = GrievanceAssignment(
            grievance_id=grievance.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Seed future assigned_at for PG admin_update_user rollback",
            is_active=True,
            assigned_at=utc_now() + timedelta(minutes=10),
        )
        h1 = GrievanceStatusHistory(
            grievance_id=grievance.grievance_id,
            from_status=None,
            to_status=GrievanceStatus.SUBMITTED.value,
            actor_type=HistoryActorType.CITIZEN.value,
            actor_user_id=citizen.user_id,
            citizen_summary="Grievance submitted.",
            internal_note=None,
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=grievance.created_at,
        )
        h2 = GrievanceStatusHistory(
            grievance_id=grievance.grievance_id,
            from_status=GrievanceStatus.SUBMITTED.value,
            to_status=GrievanceStatus.ASSIGNED.value,
            actor_type=HistoryActorType.ADMIN.value,
            actor_user_id=admin.user_id,
            citizen_summary="Assigned to officer.",
            internal_note="Initial assignment.",
            outcome_summary=None,
            outcome_actor=None,
            outcome_at=None,
            created_at=grievance.created_at + timedelta(seconds=1),
        )
        db.add_all([assignment, h1, h2])
        db.commit()
        off_id = officer.user_id
        adm_id = admin.user_id
        gid = grievance.grievance_id
        assign_id = assignment.assignment_id

    corr_id = str(uuid.uuid4())
    with runtime_sf() as db:
        live_admin = db.get(User, adm_id)
        assert live_admin is not None
        token = _correlation_id_ctx.set(corr_id)
        try:
            with pytest.raises(IntegrityError) as exc_info:
                admin_update_user(
                    db,
                    acting_admin=live_admin,
                    target_user_id=off_id,
                    payload=AdminUpdateUserRequest(is_active=False),
                )
        finally:
            _correlation_id_ctx.reset(token)

        assert _sqlstate(exc_info.value) == "23514"
        assert "active_ended_consistency" in str(exc_info.value)

        # Independent session verifies complete rollback & db_error FAILURE audit
        with runtime_sf() as verify_db:
            persisted_off = verify_db.get(User, off_id)
            persisted_g = verify_db.get(Grievance, gid)
            persisted_a = verify_db.get(GrievanceAssignment, assign_id)
            assert persisted_off is not None
            assert persisted_off.is_active is True and persisted_off.token_version == 1
            assert persisted_g is not None and persisted_g.status == GrievanceStatus.ASSIGNED.value
            assert persisted_a is not None and persisted_a.is_active is True
            assert persisted_a.ended_at is None
            assert (
                int(
                    verify_db.scalar(
                        select(func.count(GrievanceStatusHistory.history_id)).where(
                            GrievanceStatusHistory.grievance_id == gid
                        )
                    )
                    or 0
                )
                == 2
            )
            assert (
                int(
                    verify_db.scalar(
                        select(func.count(AuditLog.audit_id)).where(
                            AuditLog.action == AuditAction.GRIEVANCE_ASSIGNMENT_REVOKED.value,
                            AuditLog.resource_id == gid,
                        )
                    )
                    or 0
                )
                == 0
            )
            fail_audits = list(
                verify_db.scalars(
                    select(AuditLog).where(
                        AuditLog.action == AuditAction.ADMIN_USER_UPDATED.value,
                        AuditLog.resource_id == off_id,
                        AuditLog.outcome == AuditOutcome.FAILURE.value,
                    )
                ).all()
            )
            assert len(fail_audits) == 1
            assert fail_audits[0].actor_user_id == adm_id
            assert fail_audits[0].correlation_id == corr_id
            assert fail_audits[0].metadata_json["outcome_reason"] == "db_error"
            assert fail_audits[0].metadata_json["changed_fields"] == ["is_active"]
            assert fail_audits[0].metadata_json["security_state_changed"] is True
            assert fail_audits[0].metadata_json["revoked_assignment_count"] == 1
            assert (
                fail_audits[0].metadata_json["revocation_reason"]
                == AssignmentEndedReason.OFFICER_DEACTIVATED.value
            )

        # Original session remains usable without 25P02
        renamed = admin_update_user(
            db,
            acting_admin=live_admin,
            target_user_id=off_id,
            payload=AdminUpdateUserRequest(full_name="Officer Post-Rollback"),
        )
        assert renamed.full_name == "Officer Post-Rollback"


def test_pg_lifecycle_mutation_stale_token_race_rejected(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 12 (Fix 2): Real PG lock race blocks stale token_version on lifecycle mutations."""
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]

    # Scenario A: Officer rotates password (token_version 1 -> 2) while holding PG user lock;
    # concurrent officer_transition_grievance(RESOLVED) blocks on _lock_users, sees tv=2 != 1 -> 401.
    with runtime_sf() as db:
        off_pw = "OfficerStartPass!123"
        adm_pw = "AdminStartPass!123"
        citizen = User(
            email=f"cit-12a-{uuid.uuid4().hex[:8]}@example.invalid",
            full_name="Citizen 12A",
            password_hash=hash_password("CitizenStartPass!123"),
            role=UserRole.CITIZEN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        officer = User(
            email=f"off-12a-{uuid.uuid4().hex[:8]}@example.invalid",
            full_name="Officer 12A",
            password_hash=hash_password(off_pw),
            role=UserRole.OFFICER.value,
            department_id="D001",
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        admin = User(
            email=f"adm-12a-{uuid.uuid4().hex[:8]}@example.invalid",
            full_name="Admin 12A",
            password_hash=hash_password(adm_pw),
            role=UserRole.ADMIN.value,
            department_id=None,
            can_handle_sensitive=False,
            is_active=True,
            token_version=1,
        )
        db.add_all([citizen, officer, admin])
        db.flush()

        g_a = _create_standard_grievance(db, citizen_id=citizen.user_id)
        g_a.status = GrievanceStatus.ASSIGNED.value
        assign_a = GrievanceAssignment(
            grievance_id=g_a.grievance_id,
            officer_user_id=officer.user_id,
            department_id="D001",
            assigned_by_user_id=admin.user_id,
            assigned_by_actor_type=AssignmentActorType.ADMIN.value,
            assignment_reason="Stale token PG race assignment",
            is_active=True,
            assigned_at=utc_now() - timedelta(minutes=2),
        )
        g_b = _create_standard_grievance(db, citizen_id=citizen.user_id)
        g_b.status = GrievanceStatus.DISPUTED.value
        g_b.resolution_summary = "Prior resolution"
        g_b.resolution_actor = ResolutionActor.HUMAN_OFFICER.value
        g_b.resolved_at = utc_now() - timedelta(minutes=3)
        db.add(assign_a)
        db.commit()
        off_id = officer.user_id
        adm_id = admin.user_id
        gid_a = g_a.grievance_id
        gid_b = g_b.grievance_id

    with runtime_sf() as snap_db:
        stale_officer = snap_db.get(User, off_id)
        stale_admin = snap_db.get(User, adm_id)
        assert stale_officer is not None and stale_admin is not None
        snap_db.expunge_all()

    real_add_success_audit = auth_service_mod.add_success_audit
    real_lock_users = lifecycle_service_mod._lock_users

    def _run_pw_rotation_vs_mutation(
        *,
        user_id: str,
        old_pw: str,
        new_pw: str,
        mutation_fn: Callable[[Session], object],
    ) -> tuple[list[tuple[str, object] | None], list[tuple[str, object] | None]]:
        b_locked = threading.Event()
        proceed_b = threading.Event()
        b_ident: list[int] = []
        a_ident: list[int] = []
        a_pid_box: list[int] = []
        a_pid_ready = threading.Event()
        b_res: list[tuple[str, object] | None] = [None]
        a_res: list[tuple[str, object] | None] = [None]

        def _pause_on_pw_audit(*args, **kwargs):
            if b_ident and threading.get_ident() == b_ident[0]:
                b_locked.set()
                if not proceed_b.wait(timeout=8):
                    raise RuntimeError("Timed out waiting to commit password rotation.")
            return real_add_success_audit(*args, **kwargs)

        def _worker_rotate() -> None:
            b_ident.append(threading.get_ident())
            try:
                with runtime_sf() as db_b:
                    u_obj = db_b.get(User, user_id)
                    assert u_obj is not None
                    change_user_password(
                        db_b,
                        user=u_obj,
                        current_password=old_pw,
                        new_password=new_pw,
                    )
                    b_res[0] = ("ok", u_obj.token_version)
            except BaseException as exc:  # noqa: BLE001
                b_res[0] = ("err", exc)
                b_locked.set()

        def _worker_mutate() -> None:
            a_ident.append(threading.get_ident())
            try:
                with runtime_sf() as db_a:
                    a_res[0] = ("ok", mutation_fn(db_a))
            except BaseException as exc:  # noqa: BLE001
                a_res[0] = ("err", exc)
            finally:
                a_pid_ready.set()

        with monkeypatch.context() as mp:
            mp.setattr(auth_service_mod, "add_success_audit", _pause_on_pw_audit)
            mp.setattr(
                lifecycle_service_mod,
                "_lock_users",
                _track_thread_lock_users_pid(
                    real_lock_users,
                    target_ident_box=a_ident,
                    pid_box=a_pid_box,
                    pid_ready=a_pid_ready,
                ),
            )
            tb = threading.Thread(target=_worker_rotate, daemon=True)
            ta = threading.Thread(target=_worker_mutate, daemon=True)
            try:
                tb.start()
                assert b_locked.wait(timeout=8), "Password rotation thread did not reach user lock."
                ta.start()
                assert a_pid_ready.wait(timeout=8), "Mutation thread did not reach _lock_users."
                assert len(a_pid_box) == 1, f"Mutation failed before _lock_users: {a_res[0]}"
                _wait_for_pg_lock_waiter(runtime_engine, pid=a_pid_box[0])
            finally:
                proceed_b.set()
                tb.join(timeout=10)
                ta.join(timeout=10)

        assert not tb.is_alive() and not ta.is_alive()
        return b_res, a_res

    b_res_a, a_res_a = _run_pw_rotation_vs_mutation(
        user_id=off_id,
        old_pw=off_pw,
        new_pw="OfficerRotatedPass!456",
        mutation_fn=lambda db_a: officer_transition_grievance(
            db_a,
            officer=stale_officer,
            grievance_id=gid_a,
            payload=OfficerTransitionRequest(
                target_status=OfficerTransitionAction.RESOLVED,
                resolution_summary="Stale token transition must fail.",
            ),
        ),
    )
    assert b_res_a[0] == ("ok", 2), b_res_a[0]
    assert a_res_a[0] is not None and a_res_a[0][0] == "err"
    assert isinstance(a_res_a[0][1], HTTPException) and a_res_a[0][1].status_code == 401

    b_res_b, a_res_b = _run_pw_rotation_vs_mutation(
        user_id=adm_id,
        old_pw=adm_pw,
        new_pw="AdminRotatedPass!456",
        mutation_fn=lambda db_a: admin_adjudicate_grievance(
            db_a,
            acting_admin=stale_admin,
            grievance_id=gid_b,
            payload=AdminAdjudicateRequest(
                action=AdminAdjudicateAction.REJECT,
                citizen_summary="Stale admin token must fail.",
                rejection_reason="Must not persist with revoked JWT.",
            ),
        ),
    )
    assert b_res_b[0] == ("ok", 2), b_res_b[0]
    assert a_res_b[0] is not None and a_res_b[0][0] == "err"
    assert isinstance(a_res_b[0][1], HTTPException) and a_res_b[0][1].status_code == 401

    with runtime_sf() as db:
        ga_row = db.get(Grievance, gid_a)
        gb_row = db.get(Grievance, gid_b)
        off_row = db.get(User, off_id)
        adm_row = db.get(User, adm_id)
        assert ga_row is not None and ga_row.status == GrievanceStatus.ASSIGNED.value
        assert gb_row is not None and gb_row.status == GrievanceStatus.DISPUTED.value
        assert off_row is not None and off_row.token_version == 2
        assert adm_row is not None and adm_row.token_version == 2
        assert (
            int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.action.in_(
                            [
                                AuditAction.GRIEVANCE_STATUS_TRANSITIONED.value,
                                AuditAction.GRIEVANCE_ADJUDICATED.value,
                            ]
                        )
                    )
                )
                or 0
            )
            == 0
        )
        rej_rows = list(
            db.scalars(
                select(AuditLog).where(
                    AuditLog.action == AuditAction.AUTH_TOKEN_REJECTED.value,
                    AuditLog.outcome == AuditOutcome.DENIED.value,
                )
            ).all()
        )
        assert {
            (r.actor_user_id, r.metadata_json["route_name"], r.metadata_json["reason_code"])
            for r in rej_rows
        } == {
            (off_id, "officer_transition_grievance_endpoint", "stale_token_version"),
            (adm_id, "admin_adjudicate_grievance_endpoint", "stale_token_version"),
        }


def test_pg_phase4_ai_audit_bridge_integration(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 13: Phase 4.1 AI audit bridge on PostgreSQL with grs_app_runtime least privilege."""

    class _PgAiSmokeOutput(BaseModel):
        model_config = ConfigDict(extra="forbid", frozen=True)

        summary_label: str
        confidence: float

    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("PgAiAudit!123")

    with runtime_sf() as db:
        citizen, _officer, _admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        standard_g = _create_standard_grievance(db, citizen_id=citizen.user_id)
        now = utc_now()
        sensitive_g = Grievance(
            citizen_user_id=citizen.user_id,
            title="Sensitive harassment complaint",
            complaint_text="Confidential narrative text.",
            input_language="en",
            broad_location_taluka="Nanded",
            broad_location_locality="CIDCO",
            citizen_confirmed=True,
            category_id="C001",
            department_id="D001",
            policy_category="Safety",
            policy_subcategory="Harassment",
            policy_department_id="D001",
            policy_department_name="Public Works Department",
            policy_sla_days=2,
            policy_sensitive=True,
            policy_identity_hiding=True,
            policy_default_priority="CRITICAL",
            policy_auto_resolution_allowed=False,
            policy_requires_human_review=True,
            policy_auto_close_allowed=False,
            policy_routing_mode="HUMAN_REVIEW_REQUIRED",
            policy_note="Sensitive escalation",
            status=GrievanceStatus.UNDER_HUMAN_REVIEW.value,
            priority="CRITICAL",
            resolution_actor=None,
            ai_auto_closed=False,
            resolution_summary=None,
            reopened_count=0,
            created_at=now,
            sla_due_at=now + timedelta(days=2),
            updated_at=now,
            resolved_at=None,
            closed_at=None,
            idempotency_key=f"pg-sens-key-{uuid.uuid4().hex}",
            idempotency_request_hash="b" * 64,
        )
        db.add(sensitive_g)
        db.commit()
        std_gid = standard_g.grievance_id
        sens_gid = sensitive_g.grievance_id

    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )

    # A. Valid AI gateway audit event (AI_SYSTEM, JSONB metadata, deterministic summary)
    corr_a = str(uuid.uuid4())
    provider_a = MockLLMProvider(
        scripted_steps=[
            MockStep(
                payload=_PgAiSmokeOutput(summary_label="road_pothole", confidence=0.93),
                prompt_tokens=42,
                completion_tokens=19,
            )
        ]
    )
    gw_a = LLMGateway(config=ai_cfg, provider=provider_a)
    exec_a = AgentExecutionMetadata(
        agent_name=AuditAgentName.INTAKE_AGENT,
        correlation_id=corr_a,
        grievance_id=std_gid,
        prompt_id="foundation.structured_smoke",
        prompt_version="v1",
        redaction_mode=RedactionMode.STANDARD,
        policy_sensitive=False,
        policy_identity_hiding=False,
    )
    resp_a = gw_a.execute_structured(
        AIRequest(
            system_instruction="Return strict JSON matching _PgAiSmokeOutput.",
            user_content="Redacted civic complaint near Ward 14.",
            output_schema=_PgAiSmokeOutput,
            execution=exec_a,
        )
    )
    with runtime_sf() as db:
        entry_a = add_gateway_success_audit(
            db,
            response=resp_a,
            redactions_applied=1,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=std_gid,
        )
        db.commit()
        audit_a_id = entry_a.audit_id

    with runtime_sf() as db:
        row_a = db.scalar(
            select(AuditLog).where(
                AuditLog.audit_id == audit_a_id,
                type_coerce(AuditLog.metadata_json, JSONB).contains(
                    {
                        "prompt_id": "foundation.structured_smoke",
                        "prompt_version": "v1",
                        "execution_outcome": "SUCCESS",
                        "outcome_reason": "completed",
                    }
                ),
            )
        )
        assert row_a is not None
        assert row_a.action == AI_GATEWAY_EXECUTED_ACTION
        assert row_a.actor_type == AuditActorType.AI_SYSTEM.value
        assert row_a.actor_user_id is None
        assert row_a.agent_name == AuditAgentName.INTAKE_AGENT.value
        assert row_a.model_name == "gemini-2.5-flash"
        assert row_a.retention_class == AuditRetentionClass.STANDARD.value
        assert row_a.correlation_id == corr_a
        assert "AI gateway execution success" in row_a.summary
        assert "agent=intake_agent" in row_a.summary

    # B. Sensitive grievance -> PROTECTED retention, zero PII/secrets/raw prompt persisted
    secret_raw = (
        "RAW_SENSITIVE_MARKER My name is Sensitive Citizen, मेरा नाम प्रिया है, "
        "email=secret@example.com phone=+91 98765 43210 Aadhaar 1234 5678 9012 "
        "key=AIzaSySuperFakeSecret123456. Corridor harassment near gate."
    )
    redacted_b = redact_grievance_text(
        secret_raw,
        policy_sensitive=True,
        policy_identity_hiding=True,
    )
    assert redacted_b.summary.mode == RedactionMode.STRICT_PROTECTED
    provider_b = MockLLMProvider(
        scripted_steps=[
            MockStep(
                payload=_PgAiSmokeOutput(summary_label="safety_escalation", confidence=0.99),
                prompt_tokens=55,
                completion_tokens=16,
            )
        ]
    )
    exec_b = AgentExecutionMetadata(
        agent_name=AuditAgentName.POLICY_AGENT,
        correlation_id=str(uuid.uuid4()),
        grievance_id=sens_gid,
        prompt_id="foundation.pii_safe_normalize",
        prompt_version="v1",
        redaction_mode=redacted_b.summary.mode,
        policy_sensitive=True,
        policy_identity_hiding=True,
    )
    resp_b = LLMGateway(config=ai_cfg, provider=provider_b).execute_structured(
        AIRequest(
            system_instruction="Normalize civic complaint safely.",
            user_content=redacted_b.redacted_text,
            output_schema=_PgAiSmokeOutput,
            execution=exec_b,
        )
    )
    with runtime_sf() as db:
        entry_b = add_gateway_success_audit(
            db,
            response=resp_b,
            redactions_applied=redacted_b.summary.redactions_applied,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=sens_gid,
        )
        db.commit()
        audit_b_id = entry_b.audit_id

    with runtime_sf() as db:
        row_b = db.get(AuditLog, audit_b_id)
        assert row_b is not None
        assert row_b.retention_class == AuditRetentionClass.PROTECTED.value
        assert row_b.metadata_json["redaction_mode"] == RedactionMode.STRICT_PROTECTED.value
        assert row_b.metadata_json["redactions_applied"] >= 6
        dumped_meta = json.dumps(row_b.metadata_json)
        for forbidden in (
            "RAW_SENSITIVE_MARKER",
            "Sensitive Citizen",
            "प्रिया",
            "secret@example.com",
            "98765",
            "1234 5678 9012",
            "AIzaSySuperFakeSecret123456",
            "Corridor harassment near gate",
        ):
            assert forbidden not in row_b.summary
            assert forbidden not in dumped_meta

    # C. Unapproved model -> provider blocked (0 calls), safe SYSTEM audit without untrusted string
    unapproved_name = "evil-unapproved-model-999"
    provider_c = MockLLMProvider(
        scripted_steps=[
            MockStep(payload=_PgAiSmokeOutput(summary_label="must_never_run", confidence=1.0))
        ]
    )
    gw_c = LLMGateway(config=ai_cfg, provider=provider_c)
    with pytest.raises(UnapprovedModelError) as exc_c:
        gw_c.execute_structured(
            AIRequest(
                system_instruction="Return strict JSON.",
                user_content="Redacted text.",
                output_schema=_PgAiSmokeOutput,
                execution=exec_a,
                model_name=unapproved_name,
            )
        )
    assert len(provider_c.calls) == 0

    with runtime_sf() as db:
        record_gateway_failure_audit(
            db,
            execution=exec_a,
            model_name=unapproved_name,
            provider=AIProviderName.MOCK,
            error=exc_c.value,
            latency_ms=1,
            attempt_count=1,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=std_gid,
        )
        blocked_row = db.scalar(
            select(AuditLog).where(
                AuditLog.action == AI_GATEWAY_EXECUTED_ACTION,
                AuditLog.outcome == AuditOutcome.FAILURE.value,
                type_coerce(AuditLog.metadata_json, JSONB).contains(
                    {"outcome_reason": "unapproved_model_blocked"}
                ),
            )
        )
        assert blocked_row is not None
        assert blocked_row.actor_type == AuditActorType.SYSTEM.value
        assert blocked_row.agent_name is None
        assert blocked_row.model_name is None
        assert unapproved_name not in blocked_row.summary
        assert unapproved_name not in json.dumps(blocked_row.metadata_json)

    # D. Transaction rollback atomicity & failure isolation (audit failures not hidden)
    corr_d = str(uuid.uuid4())
    exec_d = AgentExecutionMetadata(
        agent_name=AuditAgentName.RAG_AGENT,
        correlation_id=corr_d,
        grievance_id=std_gid,
        prompt_id="foundation.structured_smoke",
        prompt_version="v1",
    )
    provider_d = MockLLMProvider(
        scripted_steps=[
            MockStep(
                payload=_PgAiSmokeOutput(summary_label="rollback_probe", confidence=0.81),
                prompt_tokens=10,
                completion_tokens=5,
            )
        ]
    )
    resp_d = LLMGateway(config=ai_cfg, provider=provider_d).execute_structured(
        AIRequest(
            system_instruction="Return strict JSON.",
            user_content="Redacted text for rollback test.",
            output_schema=_PgAiSmokeOutput,
            execution=exec_d,
        )
    )
    with runtime_sf() as db:
        # Attaching an AI audit inside a failing transaction rolls back cleanly with the business op
        add_gateway_success_audit(
            db,
            response=resp_d,
            redactions_applied=0,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=std_gid,
        )
        db.add(
            Grievance(
                citizen_user_id="non-existent-user-id",
                title="Invalid FK row to force PG 23503 rollback",
                complaint_text="Should roll back.",
                input_language="en",
                citizen_confirmed=True,
                category_id="C001",
                department_id="D001",
                policy_category="Roads",
                policy_subcategory="Potholes",
                policy_department_id="D001",
                policy_department_name="Public Works Department",
                policy_sla_days=5,
                policy_sensitive=False,
                policy_identity_hiding=False,
                policy_default_priority="HIGH",
                policy_auto_resolution_allowed=True,
                policy_requires_human_review=False,
                policy_auto_close_allowed=True,
                policy_routing_mode="STANDARD_ELIGIBLE",
                status=GrievanceStatus.SUBMITTED.value,
                priority="HIGH",
                idempotency_key=f"pg-fail-{uuid.uuid4().hex}",
                idempotency_request_hash="c" * 64,
                created_at=utc_now(),
                sla_due_at=utc_now() + timedelta(days=5),
                updated_at=utc_now(),
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        assert (
            int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.correlation_id == corr_d,
                        AuditLog.outcome == AuditOutcome.SUCCESS.value,
                    )
                )
                or 0
            )
            == 0
        )

        # Post-rollback failure audit persists cleanly on the same session without 25P02
        record_gateway_failure_audit(
            db,
            execution=exec_d,
            model_name="gemini-2.5-flash",
            provider=AIProviderName.MOCK,
            error=AIProviderUnavailableError("503 upstream down", provider="mock"),
            latency_ms=21,
            attempt_count=2,
            resource_type=AuditResourceType.GRIEVANCE,
            resource_id=std_gid,
        )
        fail_row = db.scalar(
            select(AuditLog).where(
                AuditLog.correlation_id == corr_d,
                AuditLog.outcome == AuditOutcome.FAILURE.value,
            )
        )
        assert fail_row is not None
        assert fail_row.actor_type == AuditActorType.AI_SYSTEM.value
        assert fail_row.metadata_json["error_code"] == AIErrorCode.PROVIDER_UNAVAILABLE.value
        assert fail_row.metadata_json["attempt_count"] == 2

        # Required AI failure audits fail loudly (never silently swallowed on DB/audit error)
        with pytest.raises(ProgrammingError):
            with monkeypatch.context() as mp:
                mp.setattr(
                    db,
                    "commit",
                    lambda: db.execute(text("UPDATE public.audit_logs SET summary = 'blocked'")),
                )
                record_gateway_failure_audit(
                    db,
                    execution=exec_d,
                    model_name="gemini-2.5-flash",
                    provider=AIProviderName.MOCK,
                    error=AIAuthError("401 failed", provider="mock"),
                    latency_ms=5,
                )
        db.rollback()
        # Session stays usable cleanly after explicit audit failure rollback
        assert db.scalar(select(AuditLog.audit_id).where(AuditLog.audit_id == fail_row.audit_id)) is not None

    # E. Runtime least privilege check on audit_logs (SELECT+INSERT only; UPDATE/DELETE denied)
    with runtime_sf() as db:
        privs = (
            db.execute(
                text(
                    """
                    SELECT
                        has_table_privilege(current_user, 'public.audit_logs', 'SELECT') AS can_sel,
                        has_table_privilege(current_user, 'public.audit_logs', 'INSERT') AS can_ins,
                        has_table_privilege(current_user, 'public.audit_logs', 'UPDATE') AS can_upd,
                        has_table_privilege(current_user, 'public.audit_logs', 'DELETE') AS can_del,
                        has_table_privilege(current_user, 'public.audit_logs', 'TRUNCATE') AS can_trunc
                    """
                )
            )
            .mappings()
            .one()
        )
        assert privs["can_sel"] is True
        assert privs["can_ins"] is True
        assert privs["can_upd"] is False
        assert privs["can_del"] is False
        assert privs["can_trunc"] is False

        with pytest.raises(ProgrammingError):
            db.execute(
                text("UPDATE public.audit_logs SET summary = 'tamper' WHERE audit_id = :id"),
                {"id": audit_a_id},
            )
        db.rollback()
        with pytest.raises(ProgrammingError):
            db.execute(
                text("DELETE FROM public.audit_logs WHERE audit_id = :id"),
                {"id": audit_a_id},
            )
        db.rollback()
        assert db.get(AuditLog, audit_a_id) is not None


def test_pg_phase42_intake_drafts_multilingual_and_confirmation_transaction(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 14: Phase 4.2 intake persistence, PG JSONB, 10-language constraint, and confirmation gate."""
    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("PgPhase42!123")

    with runtime_sf() as db:
        citizen, _officer, _admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        db.commit()
        citizen_id = citizen.user_id

    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )
    gw = LLMGateway(
        config=ai_cfg,
        provider=MockLLMProvider(
            scripted_steps=[
                MockStep(
                    payload=IntakeModelExtractionOutput(
                        detected_language="bho",
                        language_confidence=0.91,
                        candidate_category_id="C004",
                        title="Village water supply shortage",
                        description="हमार गाँव में कई दिन से पानी नइखे आवत।",
                        broad_location_taluka="Kinwat",
                        broad_location_locality="Panchayat Ward 3",
                        suggested_urgency=IntakeUrgencyLevel.MEDIUM,
                        extraction_confidence=0.89,
                        missing_details=["Households affected count"],
                        clarification_questions=["How many households are affected?"],
                        assistant_reply="Draft created in Bhojpuri. Review before confirming.",
                    ),
                    prompt_tokens=30,
                    completion_tokens=15,
                )
            ]
        ),
    )

    with runtime_sf() as db:
        citizen_obj = db.get(User, citizen_id)
        assert citizen_obj is not None
        draft = create_text_intake_draft(
            db,
            citizen=citizen_obj,
            payload=IntakeDraftCreateTextRequest(
                message_text="हमार गाँव में कई दिन से पानी नइखे आवत।",
                preferred_language="bho",
            ),
            llm_gateway=gw,
        )
        draft_id = draft.draft_id
        assert draft.status == IntakeDraftStatus.READY_FOR_REVIEW.value
        assert draft.submitted_grievance_id is None

        # Verify JSONB containment query on intake_drafts under grs_app_runtime
        found_draft = db.scalar(
            select(IntakeDraft).where(
                IntakeDraft.draft_id == draft_id,
                type_coerce(IntakeDraft.missing_details_json, JSONB).contains(
                    ["Households affected count"]
                ),
            )
        )
        assert found_draft is not None

        # Citizen edits draft via PATCH path
        patched = patch_citizen_intake_draft(
            db,
            citizen=citizen_obj,
            draft_id=draft_id,
            payload=IntakeDraftPatchRequest(broad_location_locality="Ward 3 East"),
        )
        assert patched.broad_location_locality == "Ward 3 East"

        # Explicit confirmation persists Grievance with 'bho' (from migration 0006 expanded check)
        confirmed_draft, grievance, is_replay = confirm_and_submit_intake_draft(
            db,
            citizen=citizen_obj,
            draft_id=draft_id,
            idempotency_key=f"pg-bho-{uuid.uuid4().hex}",
            payload=IntakeConfirmSubmitRequest(confirm_submission=True),
        )
        assert is_replay is False
        assert grievance.input_language == GrievanceLanguage.BHO.value
        assert confirmed_draft.status == IntakeDraftStatus.CONFIRMED_SUBMITTED.value
        assert confirmed_draft.submitted_grievance_id == grievance.grievance_id

        # Verify runtime privileges on intake_drafts & intake_turns
        privs = (
            db.execute(
                text(
                    """
                    SELECT
                        has_table_privilege(current_user, 'public.intake_drafts', 'SELECT') AS d_sel,
                        has_table_privilege(current_user, 'public.intake_drafts', 'INSERT') AS d_ins,
                        has_table_privilege(current_user, 'public.intake_drafts', 'UPDATE') AS d_upd,
                        has_table_privilege(current_user, 'public.intake_drafts', 'DELETE') AS d_del,
                        has_table_privilege(current_user, 'public.intake_turns', 'SELECT') AS t_sel,
                        has_table_privilege(current_user, 'public.intake_turns', 'INSERT') AS t_ins,
                        has_table_privilege(current_user, 'public.intake_turns', 'DELETE') AS t_del
                    """
                )
            )
            .mappings()
            .one()
        )
        assert privs["d_sel"] is True and privs["d_ins"] is True and privs["d_upd"] is True
        assert privs["d_del"] is False
        assert privs["t_sel"] is True and privs["t_ins"] is True
        assert privs["t_del"] is False

        # Verify DELETE denied on intake tables under runtime role
        with pytest.raises(ProgrammingError):
            db.execute(
                text("DELETE FROM public.intake_turns WHERE draft_id = :id"),
                {"id": draft_id},
            )
        db.rollback()
        assert int(db.scalar(select(func.count(IntakeTurn.turn_id)).where(IntakeTurn.draft_id == draft_id)) or 0) == 3


def test_pg_phase42_concurrent_intake_confirmation_atomic(
    pg_clean_db: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test 15: Verify PG FOR UPDATE serialization and atomic rollback on intake confirmation."""
    monkeypatch.setattr(settings, "approved_audit_model_names", ["gemini-2.5-flash"])
    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    runtime_engine: Engine = pg_clean_db["runtime_engine"]  # type: ignore[assignment]
    pw_hash = hash_password("PgAtomicConfirm!123")

    with runtime_sf() as db:
        citizen, _officer, _admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        db.commit()
        cit_id = citizen.user_id

    ai_cfg = AIConfig(
        provider=AIProviderName.MOCK,
        default_model="gemini-2.5-flash",
        approved_models=("gemini-2.5-flash",),
        max_retries=0,
    )

    def _create_pg_ready_draft(tag: str) -> str:
        gw = LLMGateway(
            config=ai_cfg,
            provider=MockLLMProvider(
                scripted_steps=[
                    MockStep(
                        payload=IntakeModelExtractionOutput(
                            detected_language="en",
                            language_confidence=0.95,
                            candidate_category_id="C004",
                            title=f"PG water outage {tag}",
                            description=f"Drinking water stopped in PG ward {tag} for 5 days.",
                            broad_location_taluka="Degloor",
                            broad_location_locality=f"Ward {tag}",
                            suggested_urgency=IntakeUrgencyLevel.MEDIUM,
                            extraction_confidence=0.92,
                            missing_details=[],
                            clarification_questions=[],
                            assistant_reply="Draft ready.",
                        )
                    )
                ]
            ),
        )
        with runtime_sf() as db:
            cit_obj = db.get(User, cit_id)
            assert cit_obj is not None
            d_obj = create_text_intake_draft(
                db,
                citizen=cit_obj,
                payload=IntakeDraftCreateTextRequest(
                    message_text=f"No water in Ward {tag}, Degloor for 5 days.",
                    preferred_language="en",
                ),
                llm_gateway=gw,
            )
            assert d_obj.status == IntakeDraftStatus.READY_FOR_REVIEW.value
            return d_obj.draft_id

    draft_diff_id = _create_pg_ready_draft("DiffRace")
    draft_same_id = _create_pg_ready_draft("SameRace")
    draft_fail_id = _create_pg_ready_draft("FailRollback")

    real_link = intake_service_mod._link_confirmed_draft
    real_get_owned = intake_service_mod._get_owned_draft

    def _run_pg_lock_race(target_draft_id: str, key1: str, key2: str):
        w1_staged = threading.Event()
        release_w1 = threading.Event()
        w2_ready = threading.Event()
        w1_ident: list[int] = []
        w2_ident: list[int] = []
        w2_pid: list[int] = []
        out1: list[tuple[str, object]] = []
        out2: list[tuple[str, object]] = []

        def _wrapped_link(*, draft: IntakeDraft, grievance: Grievance, confirmed_at):
            if w1_ident and threading.get_ident() == w1_ident[0] and draft.draft_id == target_draft_id:
                w1_staged.set()
                assert release_w1.wait(timeout=8), "Timed out waiting to release PG Worker 1"
            return real_link(draft=draft, grievance=grievance, confirmed_at=confirmed_at)

        def _wrapped_get_owned(db_sess: Session, *, citizen_user_id: str, draft_id: str, lock: bool = False):
            if lock and w2_ident and threading.get_ident() == w2_ident[0] and draft_id == target_draft_id:
                pid = int(db_sess.execute(text("SELECT pg_backend_pid()")).scalar_one())
                w2_pid.append(pid)
                w2_ready.set()
            return real_get_owned(
                db_sess,
                citizen_user_id=citizen_user_id,
                draft_id=draft_id,
                lock=lock,
            )

        def _worker(idem_key: str, ident_box: list[int], out_box: list[tuple[str, object]]) -> None:
            ident_box.append(threading.get_ident())
            try:
                with runtime_sf() as wdb:
                    cit_obj = wdb.get(User, cit_id)
                    assert cit_obj is not None
                    d_out, g_out, r_out = confirm_and_submit_intake_draft(
                        wdb,
                        citizen=cit_obj,
                        draft_id=target_draft_id,
                        idempotency_key=idem_key,
                        payload=IntakeConfirmSubmitRequest(confirm_submission=True),
                    )
                    out_box.append(("ok", (d_out.submitted_grievance_id, g_out.grievance_id, r_out)))
            except BaseException as exc:  # noqa: BLE001
                out_box.append(("err", exc))

        with monkeypatch.context() as mp:
            mp.setattr(intake_service_mod, "_link_confirmed_draft", _wrapped_link)
            mp.setattr(intake_service_mod, "_get_owned_draft", _wrapped_get_owned)

            t1 = threading.Thread(target=_worker, args=(key1, w1_ident, out1), daemon=True)
            t1.start()
            assert w1_staged.wait(timeout=6)

            t2 = threading.Thread(target=_worker, args=(key2, w2_ident, out2), daemon=True)
            t2.start()
            assert w2_ready.wait(timeout=6)
            _wait_for_pg_lock_waiter(runtime_engine, pid=w2_pid[0])

            release_w1.set()
            t1.join(timeout=8)
            t2.join(timeout=8)
            assert not t1.is_alive() and not t2.is_alive()

        return out1[0], out2[0]

    # Scenario A: Concurrent distinct Idempotency-Keys -> Worker 1 wins (created), Worker 2 gets 409
    pg_k1 = f"pg-diff-1-{uuid.uuid4().hex}"
    pg_k2 = f"pg-diff-2-{uuid.uuid4().hex}"
    res1, res2 = _run_pg_lock_race(draft_diff_id, pg_k1, pg_k2)
    assert res1[0] == "ok", res1
    assert res1[1] == (res1[1][0], res1[1][0], False)  # type: ignore[index]
    win_gid_a = res1[1][1]  # type: ignore[index]
    assert res2[0] == "err" and isinstance(res2[1], HTTPException) and res2[1].status_code == 409

    with runtime_sf() as db:
        g_list_a = list(
            db.scalars(
                select(Grievance).where(Grievance.idempotency_key.in_([pg_k1, pg_k2]))
            ).all()
        )
        assert len(g_list_a) == 1
        assert g_list_a[0].grievance_id == win_gid_a
        assert (
            int(
                db.scalar(
                    select(func.count(GrievanceStatusHistory.history_id)).where(
                        GrievanceStatusHistory.grievance_id == win_gid_a
                    )
                )
                or 0
            )
            == 1
        )
        assert (
            int(
                db.scalar(
                    select(func.count(AuditLog.audit_id)).where(
                        AuditLog.resource_id == win_gid_a,
                        AuditLog.action == AuditAction.GRIEVANCE_SUBMITTED.value,
                        AuditLog.outcome == AuditOutcome.SUCCESS.value,
                    )
                )
                or 0
            )
            == 1
        )
        d_diff = db.get(IntakeDraft, draft_diff_id)
        assert d_diff is not None
        assert d_diff.status == IntakeDraftStatus.CONFIRMED_SUBMITTED.value
        assert d_diff.submitted_grievance_id == win_gid_a

    # Scenario B: Concurrent identical Idempotency-Key -> Worker 1 creates, Worker 2 replays cleanly
    pg_same_key = f"pg-same-{uuid.uuid4().hex}"
    res_s1, res_s2 = _run_pg_lock_race(draft_same_id, pg_same_key, pg_same_key)
    assert res_s1[0] == "ok" and res_s2[0] == "ok", (res_s1, res_s2)
    assert res_s1[1][2] is False  # type: ignore[index]
    assert res_s2[1][2] is True  # type: ignore[index]
    assert res_s1[1][1] == res_s2[1][1]  # type: ignore[index]

    # Scenario C: Simulated failure after Grievance flush before draft linkage rolls back everything
    pg_fail_key = f"pg-fail-{uuid.uuid4().hex}"

    def _boom_pg_link(**_kwargs) -> None:
        raise RuntimeError("simulated pg linkage fault")

    with monkeypatch.context() as mp:
        mp.setattr(intake_service_mod, "_link_confirmed_draft", _boom_pg_link)
        with runtime_sf() as db:
            cit_obj = db.get(User, cit_id)
            assert cit_obj is not None
            with pytest.raises(RuntimeError, match="simulated pg linkage fault"):
                confirm_and_submit_intake_draft(
                    db,
                    citizen=cit_obj,
                    draft_id=draft_fail_id,
                    idempotency_key=pg_fail_key,
                    payload=IntakeConfirmSubmitRequest(confirm_submission=True),
                )

    with runtime_sf() as db:
        assert db.scalar(select(Grievance).where(Grievance.idempotency_key == pg_fail_key)) is None
        d_fail = db.get(IntakeDraft, draft_fail_id)
        assert d_fail is not None
        assert d_fail.status == IntakeDraftStatus.READY_FOR_REVIEW.value
        assert d_fail.submitted_grievance_id is None
        assert d_fail.confirmed_at is None

        # Recover cleanly after fault clears
        cit_obj = db.get(User, cit_id)
        assert cit_obj is not None
        d_ok, g_ok, r_ok = confirm_and_submit_intake_draft(
            db,
            citizen=cit_obj,
            draft_id=draft_fail_id,
            idempotency_key=pg_fail_key,
            payload=IntakeConfirmSubmitRequest(confirm_submission=True),
        )
        assert r_ok is False
        assert d_ok.submitted_grievance_id == g_ok.grievance_id
        assert d_ok.status == IntakeDraftStatus.CONFIRMED_SUBMITTED.value


def test_pg_phase412_workflow_lifecycle_and_gates(
    pg_clean_db: dict[str, object],
) -> None:
    """Test 16: Verify Phase 4.12 LangGraph durable checkpointing & HITL gates on PostgreSQL."""
    from app.agents.orchestration.service import (
        cancel_workflow,
        get_workflow_history,
        resume_workflow,
        start_grievance_workflow,
    )
    from app.ai import AIConfig, AIProviderName, LLMGateway, MockLLMProvider, MockStep
    from app.ai.communication_contracts import CommunicationDraftModelOutput
    from app.ai.recommendation_contracts import RecommendationModelOutput
    from app.models import (
        CitizenCommunication,
        CommunicationDeliveryStatus,
        CommunicationStatus,
        RecommendationStatus,
        ResolutionRecommendation,
        WorkflowCheckpoint,
        WorkflowStatus,
    )
    from app.schemas.workflow import (
        CancelWorkflowRequest,
        ResumeWorkflowRequest,
        StartWorkflowRequest,
    )

    runtime_sf: sessionmaker[Session] = pg_clean_db["runtime_session_factory"]  # type: ignore[assignment]
    pw_hash = hash_password("StrongPass!123")

    def _gw(steps: list[MockStep]) -> LLMGateway:
        cfg = AIConfig(
            provider=AIProviderName.MOCK,
            default_model="gemini-2.5-flash",
            approved_models=("gemini-2.5-flash",),
            max_retries=0,
        )
        return LLMGateway(config=cfg, provider=MockLLMProvider(scripted_steps=steps))

    rec_step = MockStep(
        payload=RecommendationModelOutput(
            recommended_next_action="Inspect pipeline pressure in Ward 4.",
            explanation="Verify valve status before updating citizen.",
            cited_chunk_ids=[],
            sop_references=[],
            supporting_evidence=[],
            facts=["Assigned to D001."],
            claims=["Disrupted service."],
            assumptions=[],
            risks_and_limitations=["Advisory only."],
            confidence=0.81,
            uncertainty_note="No KB chunks in clean PG fixture.",
            insufficient_evidence=True,
        ),
        resolved_model="gemini-2.5-flash",
    )
    comm_step = MockStep(
        payload=CommunicationDraftModelOutput(
            draft_message="Your grievance is under active inspection by the assigned department.",
            verified_facts_used=["Status: ASSIGNED"],
            tone_note="Neutral civic update.",
        ),
        resolved_model="gemini-2.5-flash",
    )

    with runtime_sf() as db:
        citizen, officer, _admin = _seed_citizen_and_officer(db, password_hash=pw_hash)
        grievance = _create_standard_grievance(db, citizen_id=citizen.user_id)
        db.commit()

        # Start workflow -> pauses at RECOMMENDATION_REVIEW
        r1 = start_grievance_workflow(
            db,
            user=officer,
            grievance_id=grievance.grievance_id,
            payload=StartWorkflowRequest(language="en", idempotency_key=f"pg-wf-{uuid.uuid4().hex}"),
            llm_gateway=_gw([rec_step]),
        )
        assert r1.workflow_status == WorkflowStatus.WAITING_FOR_REVIEW.value
        assert r1.pending_human_approval == "RECOMMENDATION_REVIEW"
        assert r1.recommendation_id is not None

        # Durable PG checkpoint rows persisted
        cp_rows = list(
            db.scalars(
                select(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == r1.workflow_run_id)
            ).all()
        )
        assert len(cp_rows) >= 1

        # Approve recommendation in DB and resume -> pauses at COMMUNICATION_APPROVAL
        rec = db.get(ResolutionRecommendation, r1.recommendation_id)
        assert rec is not None
        rec.status = RecommendationStatus.APPROVED.value
        rec.reviewed_by_user_id = officer.user_id
        rec.reviewed_at = utc_now()
        db.commit()

        r2 = resume_workflow(
            db,
            user=officer,
            workflow_run_id=r1.workflow_run_id,
            payload=ResumeWorkflowRequest(action="APPROVED"),
            llm_gateway=_gw([comm_step]),
        )
        assert r2.workflow_status == WorkflowStatus.WAITING_FOR_REVIEW.value
        assert r2.pending_human_approval == "COMMUNICATION_APPROVAL"
        assert r2.communication_id is not None

        # Approve communication in DB and resume -> completes without resolving grievance or sending
        comm = db.get(CitizenCommunication, r2.communication_id)
        assert comm is not None
        assert comm.delivery_status == CommunicationDeliveryStatus.NOT_SENT.value
        comm.status = CommunicationStatus.APPROVED.value
        comm.final_content = comm.draft_content
        comm.reviewed_by_user_id = officer.user_id
        comm.approved_at = utc_now()
        db.commit()

        r3 = resume_workflow(
            db,
            user=officer,
            workflow_run_id=r1.workflow_run_id,
            payload=ResumeWorkflowRequest(action="APPROVED"),
            llm_gateway=_gw([]),
        )
        assert r3.workflow_status in {
            WorkflowStatus.COMPLETED.value,
            WorkflowStatus.COMPLETED_WITH_WARNINGS.value,
        }
        assert r3.grievance_resolved_by_workflow is False

        hist = get_workflow_history(db, user=officer, workflow_run_id=r1.workflow_run_id)
        assert len(hist.events) >= 6

        # Verify cancel on a new paused run
        r4 = start_grievance_workflow(
            db,
            user=officer,
            grievance_id=grievance.grievance_id,
            payload=StartWorkflowRequest(language="en"),
            llm_gateway=_gw([rec_step]),
        )
        assert r4.workflow_status == WorkflowStatus.WAITING_FOR_REVIEW.value
        r4_cancelled = cancel_workflow(
            db,
            user=officer,
            workflow_run_id=r4.workflow_run_id,
            payload=CancelWorkflowRequest(reason="PG integration check"),
        )
        assert r4_cancelled.workflow_status == WorkflowStatus.CANCELLED.value
