"""Automated tests for Phase 2 dataset validation, idempotent ingestion, and policy enforcement."""

import csv
from pathlib import Path
import shutil
import sys

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.config import ROOT_DIR
from app.db.session import create_db_engine, create_session_factory
from app.ingestion import cli as ingestion_cli
from app.ingestion.loader import _dialect_insert, ingest_datasets
from app.ingestion.validator import DatasetValidationError, validate_datasets
from app.models import DepartmentDirectory, GrievanceCategoryMaster, MockGrievanceHistory
from app.services.category_policy import (
    CategoryNotFoundError,
    PolicyViolationError,
    assert_auto_close_permitted,
    get_category_policy,
    list_protected_categories,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNTHETIC_DATA_DIR = ROOT_DIR / "data" / "synthetic"


def _setup_migrated_sqlite_db(tmp_path: Path, name: str = "ingestion_test.db") -> str:
    db_file = tmp_path / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url


def _copy_synthetic_datasets(tmp_path: Path) -> Path:
    dest = tmp_path / "synthetic_copy"
    shutil.copytree(SYNTHETIC_DATA_DIR, dest)
    return dest


def test_validate_actual_synthetic_datasets_succeeds() -> None:
    validated = validate_datasets(SYNTHETIC_DATA_DIR)

    assert len(validated.departments) == 20
    assert len(validated.categories) == 30
    assert len(validated.history) == 800

    # Extra source columns must be preserved
    assert validated.departments[0]["is_real_contact"] is False
    assert "Synthetic demo routing entry" in validated.departments[0]["notes"]
    assert validated.categories[0]["responsible_department"] == "Public Works Department"
    assert validated.categories[0]["policy_note"] != ""
    assert validated.history[0]["data_origin"] == "SYNTHETIC_DEMO"


@pytest.mark.parametrize(
    ("filename", "mutator", "expected_error"),
    [
        (
            "department_directory.csv",
            lambda rows: rows.append(dict(rows[0])),
            "duplicate department_id",
        ),
        (
            "grievance_category_master.csv",
            lambda rows: rows.append(dict(rows[0])),
            "duplicate category_id",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows.append(dict(rows[0])),
            "duplicate grievance_id",
        ),
        (
            "grievance_category_master.csv",
            lambda rows: rows[0].__setitem__("responsible_department_id", "D999"),
            "responsible_department_id 'D999' not found",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("category_id", "C999"),
            "category_id 'C999' not found",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("department_id", "D999"),
            "department_id 'D999' not found",
        ),
        (
            "grievance_category_master.csv",
            lambda rows: rows[0].__setitem__("sla_days", "0"),
            "'sla_days' must be > 0",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("complaint_text", "   "),
            "missing required field 'complaint_text'",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("resolution_date", "2020-01-01"),
            "cannot precede submission_date",
        ),
        (
            "department_directory.csv",
            lambda rows: rows[0].__setitem__("is_real_contact", "yes"),
            "invalid boolean 'yes' for 'is_real_contact'",
        ),
        (
            "grievance_category_master.csv",
            lambda rows: rows[0].__setitem__("sensitive", "maybe"),
            "invalid boolean 'maybe' for 'sensitive'",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("submission_date", "17-07-2025"),
            "invalid ISO date '17-07-2025' for 'submission_date'",
        ),
        (
            "mock_grievance_history.csv",
            lambda rows: rows[0].__setitem__("resolution_date", "not-a-date"),
            "invalid ISO date 'not-a-date' for 'resolution_date'",
        ),
    ],
)
def test_pre_insert_validation_rejects_invalid_data_without_db_writes(
    tmp_path: Path,
    filename: str,
    mutator,
    expected_error: str,
) -> None:
    dataset_dir = _copy_synthetic_datasets(tmp_path)
    target_csv = dataset_dir / filename

    with target_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    mutator(rows)

    with target_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    db_url = _setup_migrated_sqlite_db(tmp_path)
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            with pytest.raises(DatasetValidationError, match=expected_error):
                ingest_datasets(session, dataset_dir)
            assert session.scalar(select(func.count()).select_from(DepartmentDirectory)) == 0
            assert session.scalar(select(func.count()).select_from(GrievanceCategoryMaster)) == 0
            assert session.scalar(select(func.count()).select_from(MockGrievanceHistory)) == 0
    finally:
        engine.dispose()


def test_missing_required_column_fails_validation(tmp_path: Path) -> None:
    dataset_dir = _copy_synthetic_datasets(tmp_path)
    dept_csv = dataset_dir / "department_directory.csv"
    with dept_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = [col for col in (reader.fieldnames or []) if col != "notes"]

    with dept_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    with pytest.raises(DatasetValidationError, match="missing required columns \\['notes'\\]"):
        validate_datasets(dataset_dir)


def test_idempotent_ingestion_and_repeated_runs(tmp_path: Path) -> None:
    dataset_dir = _copy_synthetic_datasets(tmp_path)
    db_url = _setup_migrated_sqlite_db(tmp_path)
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)

    try:
        # First ingestion
        with session_factory() as session:
            with session.begin():
                summary_1 = ingest_datasets(session, dataset_dir)

        assert summary_1.departments_processed == 20
        assert summary_1.categories_processed == 30
        assert summary_1.history_processed == 800

        # Second ingestion (unchanged) must not duplicate rows
        with session_factory() as session:
            with session.begin():
                summary_2 = ingest_datasets(session, dataset_dir)

        assert summary_2.departments_processed == 20
        assert summary_2.categories_processed == 30
        assert summary_2.history_processed == 800

        with session_factory() as session:
            assert session.scalar(select(func.count()).select_from(DepartmentDirectory)) == 20
            assert session.scalar(select(func.count()).select_from(GrievanceCategoryMaster)) == 30
            assert session.scalar(select(func.count()).select_from(MockGrievanceHistory)) == 800

            unresolved = session.get(MockGrievanceHistory, "GRV-00001")
            assert unresolved is not None
            assert unresolved.resolution_date is None
            assert unresolved.resolution_text is None
            assert unresolved.data_origin == "SYNTHETIC_DEMO"

            # Verify no sensitive or identity_hiding historical record is ai_auto_closed=True
            bad_auto_closed = session.scalar(
                select(func.count())
                .select_from(MockGrievanceHistory)
                .where(
                    (MockGrievanceHistory.sensitive.is_(True) | MockGrievanceHistory.identity_hiding.is_(True))
                    & MockGrievanceHistory.ai_auto_closed.is_(True)
                )
            )
            assert bad_auto_closed == 0

        # Third ingestion with an updated field must update cleanly without duplication
        dept_csv = dataset_dir / "department_directory.csv"
        with dept_csv.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
        rows[0]["notes"] = "Updated synthetic demo routing note."
        with dept_csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        with session_factory() as session:
            with session.begin():
                ingest_datasets(session, dataset_dir)

        with session_factory() as session:
            assert session.scalar(select(func.count()).select_from(DepartmentDirectory)) == 20
            updated_dept = session.get(DepartmentDirectory, "D001")
            assert updated_dept is not None
            assert updated_dept.notes == "Updated synthetic demo routing note."
    finally:
        engine.dispose()


def test_postgresql_upsert_sql_compiles_cleanly() -> None:
    stmt = _dialect_insert("postgresql", GrievanceCategoryMaster).values(
        [
            {
                "category_id": "C001",
                "category": "Roads",
                "subcategory": "Potholes",
                "responsible_department_id": "D001",
                "responsible_department": "Public Works Department",
                "default_assignee": "Officer",
                "sla_days": 5,
                "sensitive": False,
                "identity_hiding": False,
                "default_priority": "HIGH",
                "auto_resolution_allowed": True,
                "policy_note": "Note",
            }
        ]
    )
    upsert = stmt.on_conflict_do_update(
        index_elements=["category_id"],
        set_={"sla_days": stmt.excluded.sla_days},
    )
    compiled = str(upsert.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (category_id) DO UPDATE SET" in compiled

    with pytest.raises(ValueError, match="Unsupported database dialect"):
        _dialect_insert("mysql", GrievanceCategoryMaster)


def test_category_master_policy_enforcement(tmp_path: Path) -> None:
    db_url = _setup_migrated_sqlite_db(tmp_path)
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)

    try:
        with session_factory() as session:
            with session.begin():
                ingest_datasets(session, SYNTHETIC_DATA_DIR)

        with session_factory() as session:
            protected = list_protected_categories(session)
            assert len(protected) > 0
            for policy in protected:
                assert policy.sensitive or policy.identity_hiding
                assert policy.requires_human_review is True
                assert policy.auto_close_allowed is False
                assert policy.routing_mode == "HUMAN_REVIEW_REQUIRED"
                with pytest.raises(PolicyViolationError):
                    assert_auto_close_permitted(policy)

            # Verify a standard category read from Category Master allows configured auto-close
            standard_row = session.scalar(
                select(GrievanceCategoryMaster).where(
                    GrievanceCategoryMaster.sensitive.is_(False),
                    GrievanceCategoryMaster.identity_hiding.is_(False),
                    GrievanceCategoryMaster.auto_resolution_allowed.is_(True),
                )
            )
            assert standard_row is not None
            standard_policy = get_category_policy(session, standard_row.category_id)
            assert standard_policy.requires_human_review is False
            assert standard_policy.auto_close_allowed is True
            assert standard_policy.sla_days == standard_row.sla_days
            assert_auto_close_permitted(standard_policy)

            # Deterministic override test: even if identity_hiding=True and auto_resolution_allowed=True
            # on a custom DB row, policy reader MUST still force human review and block auto-close
            session.add(
                GrievanceCategoryMaster(
                    category_id="C_TEST_ID_HIDE",
                    category="Test",
                    subcategory="Identity Hiding Only",
                    responsible_department_id="D001",
                    responsible_department="Public Works Department",
                    default_assignee="Duty Officer",
                    sla_days=2,
                    sensitive=False,
                    identity_hiding=True,
                    default_priority="HIGH",
                    auto_resolution_allowed=True,
                    policy_note="Synthetic policy override test",
                )
            )
            session.commit()

            override_policy = get_category_policy(session, "C_TEST_ID_HIDE")
            assert override_policy.requires_human_review is True
            assert override_policy.auto_close_allowed is False
            with pytest.raises(PolicyViolationError):
                assert_auto_close_permitted(override_policy)

            with pytest.raises(CategoryNotFoundError):
                get_category_policy(session, "C_DOES_NOT_EXIST")

            # Symmetric policy override test: sensitive=True with identity_hiding=False
            # and auto_resolution_allowed=True must still require human review and block auto-close
            session.add(
                GrievanceCategoryMaster(
                    category_id="C_TEST_SENSITIVE_ONLY",
                    category="Test",
                    subcategory="Sensitive Flag Only",
                    responsible_department_id="D001",
                    responsible_department="Public Works Department",
                    default_assignee="Duty Officer",
                    sla_days=1,
                    sensitive=True,
                    identity_hiding=False,
                    default_priority="CRITICAL",
                    auto_resolution_allowed=True,
                    policy_note="Symmetric sensitive policy override test",
                )
            )
            session.commit()

            sensitive_only_policy = get_category_policy(session, "C_TEST_SENSITIVE_ONLY")
            assert sensitive_only_policy.requires_human_review is True
            assert sensitive_only_policy.auto_close_allowed is False
            assert sensitive_only_policy.routing_mode == "HUMAN_REVIEW_REQUIRED"
            assert any(p.category_id == "C_TEST_SENSITIVE_ONLY" for p in list_protected_categories(session))
            with pytest.raises(PolicyViolationError):
                assert_auto_close_permitted(sensitive_only_policy)
    finally:
        engine.dispose()


def test_malformed_csv_row_with_extra_unheadered_fields_rejected(tmp_path: Path) -> None:
    dataset_dir = _copy_synthetic_datasets(tmp_path)
    dept_csv = dataset_dir / "department_directory.csv"
    with dept_csv.open("a", encoding="utf-8", newline="") as handle:
        handle.write(
            'D999,Extra Dept,Scope,District-wide,Taluka,demo@example.invalid,Mock,MOCK-999,False,Note,UNEXPECTED_EXTRA_COL\n'
        )

    db_url = _setup_migrated_sqlite_db(tmp_path, name="extra_col_test.db")
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            with pytest.raises(DatasetValidationError, match="extra unheadered fields"):
                ingest_datasets(session, dataset_dir)
            assert session.scalar(select(func.count()).select_from(DepartmentDirectory)) == 0
    finally:
        engine.dispose()


def test_missing_and_empty_csv_files_fail_validation(tmp_path: Path) -> None:
    # 1. Missing CSV file
    missing_dir = _copy_synthetic_datasets(tmp_path / "missing_case")
    (missing_dir / "mock_grievance_history.csv").unlink()
    with pytest.raises(DatasetValidationError, match="Missing dataset file"):
        validate_datasets(missing_dir)

    # 2. Completely empty CSV file (0 bytes, missing header row)
    empty_file_dir = _copy_synthetic_datasets(tmp_path / "empty_file_case")
    (empty_file_dir / "department_directory.csv").write_text("", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="CSV file is empty or missing header row"):
        validate_datasets(empty_file_dir)

    # 3. Header-only CSV file (0 data rows)
    header_only_dir = _copy_synthetic_datasets(tmp_path / "header_only_case")
    dept_csv = header_only_dir / "department_directory.csv"
    header_line = dept_csv.read_text(encoding="utf-8-sig").splitlines()[0]
    dept_csv.write_text(header_line + "\n", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="contains 0 data rows"):
        validate_datasets(header_only_dir)


def test_mid_ingestion_db_failure_rolls_back_all_tables(tmp_path: Path) -> None:
    db_url = _setup_migrated_sqlite_db(tmp_path, name="rollback_test.db")
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)

    @event.listens_for(engine, "before_cursor_execute")
    def _fail_on_history_insert(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO mock_grievance_history" in statement:
            raise IntegrityError(statement, parameters, Exception("Simulated history insert failure"))

    try:
        with session_factory() as session:
            with pytest.raises(IntegrityError, match="Simulated history insert failure"):
                with session.begin():
                    ingest_datasets(session, SYNTHETIC_DATA_DIR)

        with session_factory() as session:
            assert session.scalar(select(func.count()).select_from(DepartmentDirectory)) == 0
            assert session.scalar(select(func.count()).select_from(GrievanceCategoryMaster)) == 0
            assert session.scalar(select(func.count()).select_from(MockGrievanceHistory)) == 0
    finally:
        event.remove(engine, "before_cursor_execute", _fail_on_history_insert)
        engine.dispose()


def test_ingestion_cli_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    db_url = _setup_migrated_sqlite_db(tmp_path, name="cli_test.db")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "app.ingestion.cli",
            "--dataset-dir",
            str(SYNTHETIC_DATA_DIR),
            "--database-url",
            db_url,
        ],
    )

    ingestion_cli.main()
    captured = capsys.readouterr()
    assert '"departments_processed": 20' in captured.out
    assert '"categories_processed": 30' in captured.out
    assert '"history_processed": 800' in captured.out
