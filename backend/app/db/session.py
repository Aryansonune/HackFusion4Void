"""Lazy SQLAlchemy engine and session creation (no connection at import time)."""

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def require_database_url(database_url: str | None = None) -> str:
    """Return a configured database URL or raise a clear configuration error."""
    resolved = database_url or settings.database_url
    if not resolved:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set DATABASE_URL in your environment or root .env file."
        )
    return resolved


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy Engine for PostgreSQL or SQLite test databases."""
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory bound to the given engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
