"""Argon2id password hashing, bounded concurrency guard, and HS256 JWT helpers."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import secrets
import threading
from typing import Any
import uuid

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from pwdlib.hashers.argon2 import Argon2Hasher

from app.config import settings
from app.db.types import utc_now

_password_hasher = PasswordHash((Argon2Hasher(),))
# Precomputed once at module load so login on unknown accounts stays uniform in timing.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("dummy-timing-guard-value-only")

_semaphore_lock = threading.Lock()
_argon2_limit_configured = settings.argon2_max_concurrency
_argon2_semaphore = threading.BoundedSemaphore(_argon2_limit_configured)


class TokenValidationError(Exception):
    """Raised when an access token is missing, malformed, expired, or invalid."""


class Argon2ConcurrencyExceededError(Exception):
    """Raised when concurrent Argon2 hashing slots are saturated beyond wait timeout."""


def configure_argon2_concurrency(max_concurrency: int) -> None:
    """Reconfigure the Argon2 concurrency semaphore (used at startup or in tests)."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be >= 1.")
    global _argon2_limit_configured, _argon2_semaphore
    with _semaphore_lock:
        _argon2_limit_configured = max_concurrency
        _argon2_semaphore = threading.BoundedSemaphore(max_concurrency)


@contextmanager
def argon2_execution_slot(
    timeout_seconds: float | None = None,
) -> Generator[None, None, None]:
    """Acquire a bounded Argon2 execution slot and always release it on exit."""
    wait_seconds = (
        settings.argon2_acquire_timeout_seconds if timeout_seconds is None else timeout_seconds
    )
    with _semaphore_lock:
        sem = _argon2_semaphore

    if not sem.acquire(timeout=wait_seconds):
        raise Argon2ConcurrencyExceededError(
            "Authentication service is temporarily busy. Please retry shortly."
        )
    try:
        yield
    finally:
        sem.release()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id inside the bounded concurrency slot."""
    with argon2_execution_slot():
        return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash inside the bounded slot."""
    with argon2_execution_slot():
        try:
            return bool(_password_hasher.verify(plain_password, password_hash))
        except (PwdlibError, ValueError):
            return False


def run_dummy_password_verify(plain_password: str) -> None:
    """Execute an Argon2 verification against a dummy hash for timing consistency."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def create_access_token(
    *,
    user_id: str,
    role: str,
    token_version: int,
    secret_key: str,
    algorithm: str = "HS256",
    expires_minutes: int = 30,
) -> tuple[str, int]:
    """Create a signed JWT access token and return ``(token, expires_in_seconds)``."""
    now = utc_now()
    expires_delta = timedelta(minutes=expires_minutes)
    expires_at = now + expires_delta
    payload = {
        "sub": user_id,
        "role": role,
        "tv": token_version,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    encoded = jwt.encode(payload, secret_key, algorithm=algorithm)
    return encoded, int(expires_delta.total_seconds())


def decode_access_token(
    token: str,
    *,
    secret_key: str,
    algorithm: str = "HS256",
) -> dict[str, Any]:
    """Decode and validate JWT signature, expiry, access token type, and claims."""
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[algorithm],
            options={"require": ["sub", "role", "tv", "type", "iat", "exp"]},
        )
    except InvalidTokenError as exc:
        raise TokenValidationError("Could not validate credentials.") from exc

    sub = payload.get("sub")
    role = payload.get("role")
    tv = payload.get("tv")
    token_type = payload.get("type")
    if token_type != "access":
        raise TokenValidationError("Could not validate credentials.")
    if not isinstance(sub, str) or not sub.strip():
        raise TokenValidationError("Could not validate credentials.")
    if not isinstance(role, str) or not role.strip():
        raise TokenValidationError("Could not validate credentials.")
    if isinstance(tv, bool) or not isinstance(tv, int) or tv < 1:
        raise TokenValidationError("Could not validate credentials.")

    return payload


def generate_refresh_token() -> str:
    """Return a high-entropy opaque URL-safe refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque refresh token for DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
