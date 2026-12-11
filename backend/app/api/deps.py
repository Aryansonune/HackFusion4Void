"""FastAPI dependencies for DB sessions, live JWT user validation, and RBAC."""

from collections.abc import Callable, Generator
import threading

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import require_jwt_secret_key, settings
from app.core.security import TokenValidationError, decode_access_token
from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.models.user import User, UserRole

_bearer_scheme = HTTPBearer(auto_error=False)
_engine_cache_lock = threading.Lock()
_engine_cache: dict[str, tuple[Engine, sessionmaker[Session]]] = {}


def _get_session_factory() -> sessionmaker[Session]:
    """Lazily initialize and cache the SQLAlchemy session factory per database URL."""
    db_url = require_database_url()
    with _engine_cache_lock:
        cached = _engine_cache.get(db_url)
        if cached is None:
            engine = create_db_engine(db_url)
            factory = create_session_factory(engine)
            _engine_cache[db_url] = (engine, factory)
            return factory
        return cached[1]


def dispose_cached_engines() -> None:
    """Dispose all cached SQLAlchemy engines safely on application shutdown."""
    with _engine_cache_lock:
        entries = list(_engine_cache.values())
        _engine_cache.clear()
    for engine, _ in entries:
        engine.dispose()


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and guarantee cleanup after the request."""
    session_factory = _get_session_factory()
    with session_factory() as session:
        yield session


def _unauthorized_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate JWT signature/expiry and verify live DB user activation, role, and token_version."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized_exception()

    try:
        secret_key = require_jwt_secret_key()
        payload = decode_access_token(
            credentials.credentials,
            secret_key=secret_key,
            algorithm=settings.jwt_algorithm,
        )
    except (TokenValidationError, RuntimeError) as exc:
        raise _unauthorized_exception() from exc

    user = db.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise _unauthorized_exception()
    if user.token_version != payload["tv"]:
        raise _unauthorized_exception()
    if user.role != payload["role"]:
        raise _unauthorized_exception()

    return user


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Build a server-side dependency restricting access to the specified DB roles."""
    allowed_values = {role.value for role in allowed_roles}

    def _role_guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_values:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return current_user

    return _role_guard
