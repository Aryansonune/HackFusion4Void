"""Phase 1 tests for Extension 1 policy data model, versioning, constraints, and V1 baseline fidelity."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.session import create_db_engine, create_session_factory
from app.models import (
    DepartmentDirectory,
    Grievance,
    GrievanceCategoryMaster,
    InvalidPolicyLifecycleTransitionError,
    PolicyCategory,
    PolicyDepartment,
    PolicyField,
    PolicyLocalRule,
    PolicyVersion,
    PolicyVersionStatus,
    User,
    UserRole,
    validate_policy_lifecycle_transition,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def test_migration_0020_seeds_faithful_v1_baseline_and_preserves_data(tmp_path: Path):
    db_file = tmp_path / "phase1_v1_seed.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url)

    # Upgrade to 0019 first and populate V1 tables + an existing grievance
    command.upgrade(cfg, "0019_phase418_refresh_tokens")
    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        db.add(
            DepartmentDirectory(
                department_id="D001",
                department_name="Public Works Department",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="Nanded",
                contact_email_demo="pwd@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="MOCK-WEBHOOK-D001",
                is_real_contact=False,
                notes="Synthetic",
            )
        )
        db.flush()
        db.add(
            GrievanceCategoryMaster(
                category_id="C001",
                category="Roads and Infrastructure",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="Public Works Department",
                default_assignee="PWD Duty Officer",
                sla_days=5,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="Standard",
            )
        )
        db.add(
            User(
                user_id="u-cit-1",
                email="cit@example.invalid",
                full_name="Citizen One",
                password_hash="hash",
                role=UserRole.CITIZEN.value,
                is_active=True,
                token_version=1,
            )
        )
        db.flush()
        db.add(
            Grievance(
                grievance_id="g-existing-1",
                citizen_user_id="u-cit-1",
                category_id="C001",
                department_id="D001",
                policy_category="Roads and Infrastructure",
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
                policy_note="Standard",
                title="Pothole on Station Road",
                complaint_text="Deep pothole in Nanded",
                input_language="en",
                broad_location_taluka="Nanded",
                broad_location_locality="Station Road",
                status="SUBMITTED",
                priority="HIGH",
                sla_due_at=datetime.now(timezone.utc) + timedelta(days=5),
                idempotency_key="idem-1",
                idempotency_request_hash="a" * 64,
            )
        )
        db.commit()
    engine.dispose()

    # Now upgrade to 0020
    command.upgrade(cfg, "head")
    engine2 = create_db_engine(db_url)
    sf2 = create_session_factory(engine2)
    with sf2() as db:
        v1 = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V1"))
        assert v1 is not None
        assert v1.status == PolicyVersionStatus.ACTIVE.value
        assert v1.policy_scope == "GLOBAL"

        depts = db.scalars(
            select(PolicyDepartment).where(PolicyDepartment.policy_version_id == v1.version_id)
        ).all()
        cats = db.scalars(
            select(PolicyCategory).where(PolicyCategory.policy_version_id == v1.version_id)
        ).all()
        assert len(depts) == 1
        assert depts[0].department_id == "D001"
        assert depts[0].mock_webhook_id == "MOCK-WEBHOOK-D001"
        assert len(cats) == 1
        assert cats[0].category_id == "C001"
        assert cats[0].sla_days == 5
        assert cats[0].auto_resolution_allowed is True

        # Existing grievance is untouched
        g_count = db.scalar(select(func.count()).select_from(Grievance))
        assert g_count == 1
        g = db.get(Grievance, "g-existing-1")
        assert g is not None
        assert g.policy_sla_days == 5
    engine2.dispose()

    # Verify clean downgrade to 0019 preserves existing grievance
    command.downgrade(cfg, "0019_phase418_refresh_tokens")
    engine3 = create_db_engine(db_url)
    with create_session_factory(engine3)() as db:
        assert db.scalar(select(func.count()).select_from(Grievance)) == 1
    engine3.dispose()


def test_version_scoped_uniqueness_and_foreign_key_constraints(tmp_path: Path):
    db_file = tmp_path / "phase1_constraints.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        v2 = PolicyVersion(
            version_code="V2",
            policy_scope="GLOBAL",
            status=PolicyVersionStatus.VALIDATED.value,
            content_hash="b" * 64,
        )
        v3 = PolicyVersion(
            version_code="V3",
            policy_scope="GLOBAL",
            status=PolicyVersionStatus.IMPORTED.value,
            content_hash="c" * 64,
        )
        db.add_all([v2, v3])
        db.flush()

        # Same department_id D001 is allowed across different versions V2 and V3
        db.add(
            PolicyDepartment(
                policy_version_id=v2.version_id,
                department_id="D001",
                department_name="PWD",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        db.add(
            PolicyDepartment(
                policy_version_id=v3.version_id,
                department_id="D001",
                department_name="PWD V3",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        db.commit()

        # Duplicate department_id in same version V2 must fail
        db.add(
            PolicyDepartment(
                policy_version_id=v2.version_id,
                department_id="D001",
                department_name="Dup",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Broken department FK in same version must fail
        db.add(
            PolicyCategory(
                policy_version_id=v2.version_id,
                category_id="C001",
                category="Roads",
                subcategory="Potholes",
                responsible_department_id="D999",
                responsible_department="Unknown",
                default_assignee="None",
                sla_days=4,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="n",
                required_fields="landmark",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Only one ACTIVE policy per scope is allowed (V1 is already ACTIVE)
        db.add(
            PolicyVersion(
                version_code="V99",
                policy_scope="GLOBAL",
                status=PolicyVersionStatus.ACTIVE.value,
                content_hash="d" * 64,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Local rule with nonpositive SLA must fail
        db.add(
            PolicyCategory(
                policy_version_id=v2.version_id,
                category_id="C001",
                category="Roads",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="PWD",
                default_assignee="Officer",
                sla_days=4,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="n",
                required_fields="landmark",
            )
        )
        db.add(
            PolicyField(
                policy_version_id=v2.version_id,
                field_id="landmark",
                prompt="Nearest landmark",
                field_type="text",
                constraint_expr="",
            )
        )
        db.flush()
        db.add(
            PolicyLocalRule(
                policy_version_id=v2.version_id,
                category_id="C001",
                taluka="Nanded",
                department_id="D001",
                sla_days=0,
                require_review=False,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    engine.dispose()


def test_policy_lifecycle_transitions():
    assert validate_policy_lifecycle_transition("IMPORTED", "VALIDATED") == PolicyVersionStatus.VALIDATED
    assert validate_policy_lifecycle_transition("VALIDATED", "ACTIVE") == PolicyVersionStatus.ACTIVE
    assert validate_policy_lifecycle_transition("ACTIVE", "SUPERSEDED") == PolicyVersionStatus.SUPERSEDED
    assert validate_policy_lifecycle_transition("IMPORTED", "REJECTED") == PolicyVersionStatus.REJECTED

    with pytest.raises(InvalidPolicyLifecycleTransitionError):
        validate_policy_lifecycle_transition("IMPORTED", "ACTIVE")
    with pytest.raises(InvalidPolicyLifecycleTransitionError):
        validate_policy_lifecycle_transition("REJECTED", "ACTIVE")
    with pytest.raises(InvalidPolicyLifecycleTransitionError):
        validate_policy_lifecycle_transition("SUPERSEDED", "ACTIVE")


def test_orm_lifecycle_guard_and_snapshot_immutability_sqlite(tmp_path: Path):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    db_file = tmp_path / "phase1_immutability.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_make_alembic_config(db_url), "head")

    engine = create_db_engine(db_url)
    sf = create_session_factory(engine)
    with sf() as db:
        # Invalid field_type & evidence_mode & duplicate (category_id, taluka) & cross-version FK
        v2 = PolicyVersion(
            version_code="V2",
            policy_scope="GLOBAL",
            status=PolicyVersionStatus.IMPORTED.value,
            content_hash="e" * 64,
        )
        v3 = PolicyVersion(
            version_code="V3",
            policy_scope="GLOBAL",
            status=PolicyVersionStatus.IMPORTED.value,
            content_hash="f" * 64,
        )
        db.add_all([v2, v3])
        db.commit()
        v2_id = v2.version_id
        v3_id = v3.version_id

        # Invalid field_type
        db.add(
            PolicyField(
                policy_version_id=v2_id,
                field_id="bad_field",
                prompt="Bad",
                field_type="date",
                constraint_expr="",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        db.add(
            PolicyDepartment(
                policy_version_id=v2_id,
                department_id="D001",
                department_name="PWD",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        db.flush()

        # Invalid evidence_mode
        db.add(
            PolicyCategory(
                policy_version_id=v2_id,
                category_id="C001",
                category="Roads",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="PWD",
                default_assignee="Officer",
                sla_days=4,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="n",
                required_fields="",
                evidence_mode="video_only",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Re-create valid V2 + V3 dept/cat to test duplicate local rule and cross-version FK
        db.add(
            PolicyDepartment(
                policy_version_id=v2_id,
                department_id="D001",
                department_name="PWD",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        db.flush()
        db.add(
            PolicyCategory(
                policy_version_id=v2_id,
                category_id="C001",
                category="Roads",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="PWD",
                default_assignee="Officer",
                sla_days=4,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="n",
                required_fields="",
                evidence_mode="before_after",
            )
        )
        db.flush()

        # Cross-version composite FK: V3 local rule referencing V2 category C001 (V3 has no C001)
        db.add(
            PolicyLocalRule(
                policy_version_id=v3_id,
                category_id="C001",
                taluka="Nanded",
                department_id="D001",
                sla_days=2,
                require_review=False,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Re-seed V2 dept + cat + local rule, then test duplicate local rule & lifecycle/immutability
        db.add(
            PolicyDepartment(
                policy_version_id=v2_id,
                department_id="D001",
                department_name="PWD",
                service_scope="Roads",
                jurisdiction_type="District-wide",
                jurisdiction_mapping="All",
                contact_email_demo="a@example.invalid",
                contact_channel="Mock",
                mock_webhook_id="WH-1",
                is_real_contact=False,
                notes="n",
            )
        )
        db.flush()
        db.add(
            PolicyCategory(
                policy_version_id=v2_id,
                category_id="C001",
                category="Roads",
                subcategory="Potholes",
                responsible_department_id="D001",
                responsible_department="PWD",
                default_assignee="Officer",
                sla_days=4,
                sensitive=False,
                identity_hiding=False,
                default_priority="HIGH",
                auto_resolution_allowed=True,
                policy_note="n",
                required_fields="",
                evidence_mode="before_after",
            )
        )
        db.flush()
        db.add(
            PolicyLocalRule(
                policy_version_id=v2_id,
                category_id="C001",
                taluka="Nanded",
                department_id="D001",
                sla_days=3,
                require_review=False,
            )
        )
        db.commit()

        # Duplicate (policy_version_id, category_id, taluka)
        db.add(
            PolicyLocalRule(
                policy_version_id=v2_id,
                category_id="C001",
                taluka="Nanded",
                department_id="D001",
                sla_days=2,
                require_review=True,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # ORM before_flush lifecycle guard blocks IMPORTED -> ACTIVE directly
        v2_row = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V2"))
        assert v2_row is not None
        v2_row.status = PolicyVersionStatus.ACTIVE.value
        with pytest.raises(InvalidPolicyLifecycleTransitionError):
            db.flush()
        db.rollback()

        # Valid transitions: V2 IMPORTED -> VALIDATED, V1 ACTIVE -> SUPERSEDED, V2 VALIDATED -> ACTIVE
        v1_row = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V1"))
        v2_row = db.scalar(select(PolicyVersion).where(PolicyVersion.version_code == "V2"))
        assert v1_row is not None and v2_row is not None
        v2_row.status = PolicyVersionStatus.VALIDATED.value
        db.commit()

        v1_row.status = PolicyVersionStatus.SUPERSEDED.value
        db.flush()
        v2_row.status = PolicyVersionStatus.ACTIVE.value
        db.commit()

        # DB trigger blocks UPDATE/DELETE/INSERT on ACTIVE V2 snapshot rows
        with pytest.raises(DBAPIError):
            db.execute(
                text("UPDATE policy_categories SET sla_days = 99 WHERE policy_version_id = :vid"),
                {"vid": v2_row.version_id},
            )
        db.rollback()

        with pytest.raises(DBAPIError):
            db.execute(
                text("DELETE FROM policy_local_rules WHERE policy_version_id = :vid"),
                {"vid": v2_row.version_id},
            )
        db.rollback()

        # DB trigger also blocks SUPERSEDED -> ACTIVE via raw SQL
        with pytest.raises(DBAPIError):
            db.execute(
                text("UPDATE policy_versions SET status = 'ACTIVE' WHERE version_id = :vid"),
                {"vid": v1_row.version_id},
            )
        db.rollback()
    engine.dispose()


def test_postgresql_phase1_constraints_immutability_and_lifecycle():
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from app.config import settings

    db_url = settings.database_url
    if not db_url or not db_url.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL is not configured.")

    engine = create_db_engine(db_url)
    # Run everything inside a rolled-back transaction so grievance_test remains 100% spotless
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            sf = create_session_factory(conn)
            with sf() as db:
                v_test = PolicyVersion(
                    version_code="V_PG_TEST_ISO",
                    policy_scope="GLOBAL",
                    status=PolicyVersionStatus.IMPORTED.value,
                    content_hash="1" * 64,
                )
                db.add(v_test)
                db.flush()

                # 1. Invalid field_type rejected by PG check constraint
                sp1 = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    db.execute(
                        text(
                            "INSERT INTO policy_fields (id, policy_version_id, field_id, prompt, field_type, constraint_expr) "
                            "VALUES ('pf-bad', :vid, 'f1', 'p', 'invalid_type', '')"
                        ),
                        {"vid": v_test.version_id},
                    )
                sp1.rollback()

                # 2. Insert valid dept, then test invalid evidence_mode and sla_days <= 0
                db.execute(
                    text(
                        "INSERT INTO policy_departments (id, policy_version_id, department_id, department_name, "
                        "service_scope, jurisdiction_type, jurisdiction_mapping, contact_email_demo, "
                        "contact_channel, mock_webhook_id, is_real_contact, notes) "
                        "VALUES ('pd-1', :vid, 'D001', 'PWD', 'Roads', 'District', 'All', 'a@b.invalid', 'Mock', 'WH1', false, 'n')"
                    ),
                    {"vid": v_test.version_id},
                )

                sp2 = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    db.execute(
                        text(
                            "INSERT INTO policy_categories (id, policy_version_id, category_id, category, subcategory, "
                            "responsible_department_id, responsible_department, default_assignee, sla_days, sensitive, "
                            "identity_hiding, default_priority, auto_resolution_allowed, policy_note, required_fields, evidence_mode) "
                            "VALUES ('pc-bad1', :vid, 'C001', 'Roads', 'Potholes', 'D001', 'PWD', 'Off', 0, false, false, 'HIGH', true, 'n', '', 'before_after')"
                        ),
                        {"vid": v_test.version_id},
                    )
                sp2.rollback()

                sp3 = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    db.execute(
                        text(
                            "INSERT INTO policy_categories (id, policy_version_id, category_id, category, subcategory, "
                            "responsible_department_id, responsible_department, default_assignee, sla_days, sensitive, "
                            "identity_hiding, default_priority, auto_resolution_allowed, policy_note, required_fields, evidence_mode) "
                            "VALUES ('pc-bad2', :vid, 'C001', 'Roads', 'Potholes', 'D001', 'PWD', 'Off', 4, false, false, 'HIGH', true, 'n', '', 'bad_mode')"
                        ),
                        {"vid": v_test.version_id},
                    )
                sp3.rollback()

                # 3. Valid category + local rule, then duplicate (policy_version_id, category_id, taluka)
                db.execute(
                    text(
                        "INSERT INTO policy_categories (id, policy_version_id, category_id, category, subcategory, "
                        "responsible_department_id, responsible_department, default_assignee, sla_days, sensitive, "
                        "identity_hiding, default_priority, auto_resolution_allowed, policy_note, required_fields, evidence_mode) "
                        "VALUES ('pc-1', :vid, 'C001', 'Roads', 'Potholes', 'D001', 'PWD', 'Off', 4, false, false, 'HIGH', true, 'n', '', 'before_after')"
                    ),
                    {"vid": v_test.version_id},
                )
                db.execute(
                    text(
                        "INSERT INTO policy_local_rules (id, policy_version_id, category_id, taluka, department_id, sla_days, require_review) "
                        "VALUES ('plr-1', :vid, 'C001', 'Nanded', 'D001', 3, false)"
                    ),
                    {"vid": v_test.version_id},
                )
                sp4 = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    db.execute(
                        text(
                            "INSERT INTO policy_local_rules (id, policy_version_id, category_id, taluka, department_id, sla_days, require_review) "
                            "VALUES ('plr-dup', :vid, 'C001', 'Nanded', 'D001', 2, true)"
                        ),
                        {"vid": v_test.version_id},
                    )
                sp4.rollback()

                # 4. Cross-version composite FK rejection against V1 (V1 has no D999)
                sp5 = conn.begin_nested()
                with pytest.raises(IntegrityError):
                    db.execute(
                        text(
                            "INSERT INTO policy_local_rules (id, policy_version_id, category_id, taluka, department_id, sla_days, require_review) "
                            "VALUES ('plr-fk', :vid, 'C999', 'Nanded', 'D001', 2, false)"
                        ),
                        {"vid": v_test.version_id},
                    )
                sp5.rollback()

                # 5. Lifecycle guard in PG trigger: IMPORTED -> ACTIVE directly must fail
                sp6 = conn.begin_nested()
                with pytest.raises(DBAPIError):
                    db.execute(
                        text("UPDATE policy_versions SET status = 'ACTIVE' WHERE version_id = :vid"),
                        {"vid": v_test.version_id},
                    )
                sp6.rollback()

                # 6. Activate V_PG_TEST_ISO after superseding V1 inside savepoint, then verify child UPDATE/DELETE rejected
                db.execute(text("UPDATE policy_versions SET status = 'VALIDATED' WHERE version_id = :vid"), {"vid": v_test.version_id})
                db.execute(text("UPDATE policy_versions SET status = 'SUPERSEDED' WHERE version_code = 'V1'"))
                db.execute(text("UPDATE policy_versions SET status = 'ACTIVE' WHERE version_id = :vid"), {"vid": v_test.version_id})

                sp7 = conn.begin_nested()
                with pytest.raises(DBAPIError):
                    db.execute(
                        text("UPDATE policy_categories SET sla_days = 10 WHERE id = 'pc-1'")
                    )
                sp7.rollback()

                sp8 = conn.begin_nested()
                with pytest.raises(DBAPIError):
                    db.execute(
                        text("DELETE FROM policy_local_rules WHERE id = 'plr-1'")
                    )
                sp8.rollback()
        finally:
            tx.rollback()
    engine.dispose()
