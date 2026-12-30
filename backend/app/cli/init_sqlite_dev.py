"""Initialize and seed an isolated local SQLite database for manual browser testing.

Refuses to run against non-SQLite databases so PostgreSQL can never be touched.
"""

from pathlib import Path
import sys
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select

from app.ai.rag_kb_loader import ingest_knowledge_docs_dir
from app.config import ROOT_DIR, settings
from app.core.security import hash_password
from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.ingestion.loader import ingest_datasets
from app.models import AutonomousRoutingConfig, OfficerRoutingProfile, User, UserRole
from app.services.autonomous_routing_service import get_or_create_routing_config

BACKEND_DIR = Path(__file__).resolve().parents[2]
SYNTHETIC_DATA_DIR = ROOT_DIR / "data" / "synthetic"

REQUIRED_TABLES = (
    "officer_pins",
    "officer_routing_profiles",
    "assignment_decisions",
    "assignment_exceptions",
    "system_notifications",
    "cross_department_tasks",
    "task_dependencies",
    "task_transfers",
    "autonomous_routing_config",
)


def _ensure_user(
    db,
    *,
    email: str,
    full_name: str,
    password: str,
    role: UserRole,
    department_id: str | None = None,
    can_handle_sensitive: bool = False,
    is_designated_duty_officer: bool = False,
    officer_level: str | None = None,
) -> User:
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        if role == UserRole.OFFICER and officer_level and existing.officer_level is None:
            existing.officer_level = officer_level
        return existing
    user = User(
        user_id=str(uuid.uuid4()),
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        role=role.value,
        department_id=department_id,
        can_handle_sensitive=can_handle_sensitive,
        officer_level=officer_level if role == UserRole.OFFICER else None,
        is_active=True,
        token_version=1,
    )
    db.add(user)
    db.flush()
    if role == UserRole.OFFICER:
        db.add(
            OfficerRoutingProfile(
                user_id=user.user_id,
                is_available=True,
                jurisdiction_area="Nanded",
                skills_json=[],
                is_designated_duty_officer=is_designated_duty_officer,
            )
        )
    return user


def main() -> int:
    db_url = require_database_url()
    if not db_url.startswith("sqlite:///"):
        print(
            f"REFUSED: init_sqlite_dev.py only runs against sqlite:/// URLs (got {db_url.split(':', 1)[0]}).",
            file=sys.stderr,
        )
        return 1

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            print(f"ERROR: Missing required tables after migration: {missing}", file=sys.stderr)
            return 1

        session_factory = create_session_factory(engine)
        with session_factory() as db:
            ingest_datasets(db, SYNTHETIC_DATA_DIR)
            cfg: AutonomousRoutingConfig = get_or_create_routing_config(db)
            cfg.auto_assignment_enabled = True

            # Local SQLite testing accounts only (never used in PostgreSQL)
            local_admin = _ensure_user(
                db,
                email="admin@local.test",
                full_name="Local Test Admin",
                password="LocalAdminPass!123",
                role=UserRole.ADMIN,
            )
            db.flush()
            ingest_knowledge_docs_dir(
                db,
                acting_admin=local_admin,
                docs_dir=SYNTHETIC_DATA_DIR / "knowledge_docs",
            )
            _ensure_user(
                db,
                email="citizen@local.test",
                full_name="Local Test Citizen",
                password="LocalCitizenPass!123",
                role=UserRole.CITIZEN,
            )
            _ensure_user(
                db,
                email="shrikant.d002@local.test",
                full_name="Shrikant Kadam",
                password="LocalOfficerPass!123",
                role=UserRole.OFFICER,
                department_id="D002",
                is_designated_duty_officer=True,
                officer_level="duty",
            )
            _ensure_user(
                db,
                email="senior.d002@local.test",
                full_name="Senior Water Officer",
                password="LocalOfficerPass!123",
                role=UserRole.OFFICER,
                department_id="D002",
                can_handle_sensitive=True,
                officer_level="senior",
            )
            _ensure_user(
                db,
                email="officer2.d002@local.test",
                full_name="Water Officer Two",
                password="LocalOfficerPass!123",
                role=UserRole.OFFICER,
                department_id="D002",
            )
            _ensure_user(
                db,
                email="pwd.d001@local.test",
                full_name="PWD Duty Officer",
                password="LocalOfficerPass!123",
                role=UserRole.OFFICER,
                department_id="D001",
                is_designated_duty_officer=True,
            )
            _ensure_user(
                db,
                email="elec.d005@local.test",
                full_name="Electrical Safety Officer",
                password="LocalOfficerPass!123",
                role=UserRole.OFFICER,
                department_id="D005",
                can_handle_sensitive=True,
                is_designated_duty_officer=True,
            )
            db.commit()

        print(f"SQLite local testing DB ready: {settings.sqlite_db_path}")
        print(f"Verified required tables: {', '.join(REQUIRED_TABLES)}")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
