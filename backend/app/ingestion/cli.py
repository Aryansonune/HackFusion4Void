"""CLI entrypoint for validated, idempotent synthetic dataset ingestion."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from app.config import settings
from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.ingestion.loader import ingest_datasets


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate and idempotently ingest HackFusion 4.0 synthetic CSV datasets."
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=settings.dataset_dir,
        help="Directory containing department_directory.csv, grievance_category_master.csv, and mock_grievance_history.csv.",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="Optional database URL override (defaults to DATABASE_URL setting).",
    )
    args = parser.parse_args()

    db_url = require_database_url(args.database_url)
    engine = create_db_engine(db_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            with session.begin():
                summary = ingest_datasets(session, args.dataset_dir)
    finally:
        engine.dispose()

    print(json.dumps(asdict(summary), indent=2))


if __name__ == "__main__":
    main()
