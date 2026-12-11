"""Idempotent dataset ingestion supporting both PostgreSQL and SQLite dialects."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.ingestion.validator import validate_datasets
from app.models import DepartmentDirectory, GrievanceCategoryMaster, MockGrievanceHistory

SQLITE_BATCH_SIZE = 40
POSTGRES_BATCH_SIZE = 250


@dataclass(frozen=True)
class IngestionSummary:
    """Record counts processed during a validated idempotent ingestion run."""

    departments_processed: int
    categories_processed: int
    history_processed: int


def _dialect_insert(dialect_name: str, model: type[Any]):
    if dialect_name == "postgresql":
        return pg_insert(model)
    if dialect_name == "sqlite":
        return sqlite_insert(model)
    raise ValueError(f"Unsupported database dialect for idempotent upsert: {dialect_name}")


def _upsert_batches(
    session: Session,
    model: type[Any],
    pk_column: str,
    rows: list[dict[str, Any]],
) -> int:
    if not rows:
        return 0

    dialect_name = session.get_bind().dialect.name
    batch_size = SQLITE_BATCH_SIZE if dialect_name == "sqlite" else POSTGRES_BATCH_SIZE
    update_columns = [key for key in rows[0].keys() if key != pk_column]

    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        stmt = _dialect_insert(dialect_name, model).values(chunk)
        update_map = {col: getattr(stmt.excluded, col) for col in update_columns}
        update_map["ingested_at"] = func.now()
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=[pk_column],
            set_=update_map,
        )
        session.execute(upsert_stmt)

    return len(rows)


def ingest_datasets(session: Session, dataset_dir: Path) -> IngestionSummary:
    """Validate CSVs in full, then upsert in parent-to-child order within the session."""
    validated = validate_datasets(dataset_dir)

    dept_count = _upsert_batches(
        session,
        DepartmentDirectory,
        "department_id",
        validated.departments,
    )
    cat_count = _upsert_batches(
        session,
        GrievanceCategoryMaster,
        "category_id",
        validated.categories,
    )
    history_count = _upsert_batches(
        session,
        MockGrievanceHistory,
        "grievance_id",
        validated.history,
    )

    return IngestionSummary(
        departments_processed=dept_count,
        categories_processed=cat_count,
        history_processed=history_count,
    )
