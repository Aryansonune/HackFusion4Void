"""Fail-closed URL, parallelism, and failure-safe cleanup guards for PostgreSQL tests."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from typing import Any
from urllib.parse import urlsplit
import warnings

from sqlalchemy.engine import URL, make_url

PG_TEST_MIGRATOR_ENV = "PG_TEST_MIGRATOR_URL"
PG_TEST_RUNTIME_ENV = "PG_TEST_RUNTIME_URL"

ALLOWED_PG_TEST_DRIVER = "postgresql+psycopg"
ALLOWED_PG_TEST_HOST = "127.0.0.1"
ALLOWED_PG_TEST_PORT = 55432
ALLOWED_PG_TEST_DATABASE = "grievance_test"

# Signed 64-bit integer key for PostgreSQL session-level pg_try_advisory_lock/unlock.
PG_TEST_ADVISORY_LOCK_KEY = 5139543250656445780


class PgTestConfigError(ValueError):
    """Raised when opt-in PostgreSQL test configuration fails safety validation."""


@dataclass(frozen=True)
class ValidatedPgTestConfig:
    """Validated non-superuser dual-role PostgreSQL URLs for grievance_test only."""

    migrator_url: str
    runtime_url: str
    migrator_user: str
    runtime_user: str
    host: str
    port: int
    database: str

    def __repr__(self) -> str:
        return (
            f"ValidatedPgTestConfig(host={self.host!r}, port={self.port!r}, "
            f"database={self.database!r}, migrator_user={self.migrator_user!r}, "
            f"runtime_user={self.runtime_user!r})"
        )


def reject_parallel_xdist(
    config: Any = None,
    environ: Mapping[str, str] | None = None,
) -> None:
    """Reject pytest-xdist or parallel worker execution for single-DB PostgreSQL tests."""
    env = os.environ if environ is None else environ
    worker_id = (env.get("PYTEST_XDIST_WORKER") or "").strip()
    if worker_id or (config is not None and hasattr(config, "workerinput")):
        raise PgTestConfigError(
            "PostgreSQL integration tests must run serially without pytest-xdist workers."
        )


def _validate_single_pg_url(raw_url: str, *, env_name: str) -> URL:
    cleaned = raw_url.strip()
    if not cleaned:
        raise PgTestConfigError(f"{env_name} must not be blank.")

    if "?" in cleaned or "#" in cleaned:
        raise PgTestConfigError(
            f"{env_name} must not include URL query parameters or fragments."
        )

    try:
        split = urlsplit(cleaned)
    except Exception:
        raise PgTestConfigError(
            f"{env_name} is malformed and could not be parsed."
        ) from None

    if split.query or split.fragment:
        raise PgTestConfigError(
            f"{env_name} must not include URL query parameters or fragments."
        )

    try:
        parsed = make_url(cleaned)
    except Exception:
        raise PgTestConfigError(
            f"{env_name} is malformed and could not be parsed."
        ) from None

    if parsed.drivername != ALLOWED_PG_TEST_DRIVER:
        raise PgTestConfigError(
            f"{env_name} must use driver '{ALLOWED_PG_TEST_DRIVER}', got '{parsed.drivername}'."
        )

    if parsed.query:
        raise PgTestConfigError(
            f"{env_name} must not include URL query parameters."
        )

    if parsed.host != ALLOWED_PG_TEST_HOST:
        raise PgTestConfigError(
            f"{env_name} host must be '{ALLOWED_PG_TEST_HOST}' only, got '{parsed.host}'."
        )

    if parsed.port != ALLOWED_PG_TEST_PORT:
        raise PgTestConfigError(
            f"{env_name} port must be {ALLOWED_PG_TEST_PORT}, got {parsed.port!r}."
        )

    if parsed.database != ALLOWED_PG_TEST_DATABASE:
        raise PgTestConfigError(
            f"{env_name} database must be exactly '{ALLOWED_PG_TEST_DATABASE}', "
            f"got '{parsed.database}'."
        )

    username = (parsed.username or "").strip()
    if not username:
        raise PgTestConfigError(f"{env_name} must include a database username.")

    if username.lower() == "postgres":
        raise PgTestConfigError(
            f"{env_name} must never use the 'postgres' superuser role."
        )

    if not parsed.password or not parsed.password.strip():
        raise PgTestConfigError(f"{env_name} must include a non-empty password.")

    return parsed


def resolve_pg_test_urls(
    environ: Mapping[str, str] | None = None,
) -> ValidatedPgTestConfig | None:
    """Validate optional PostgreSQL integration URLs; return None when both are unset."""
    env = os.environ if environ is None else environ
    migrator_raw = env.get(PG_TEST_MIGRATOR_ENV)
    runtime_raw = env.get(PG_TEST_RUNTIME_ENV)

    has_migrator = migrator_raw is not None and bool(migrator_raw.strip())
    has_runtime = runtime_raw is not None and bool(runtime_raw.strip())

    if not has_migrator and not has_runtime:
        if migrator_raw is not None or runtime_raw is not None:
            raise PgTestConfigError(
                f"{PG_TEST_MIGRATOR_ENV} and {PG_TEST_RUNTIME_ENV} cannot be whitespace-only."
            )
        return None

    if has_migrator != has_runtime:
        raise PgTestConfigError(
            f"Both {PG_TEST_MIGRATOR_ENV} and {PG_TEST_RUNTIME_ENV} must be configured together."
        )

    assert migrator_raw is not None and runtime_raw is not None
    migrator_parsed = _validate_single_pg_url(migrator_raw, env_name=PG_TEST_MIGRATOR_ENV)
    runtime_parsed = _validate_single_pg_url(runtime_raw, env_name=PG_TEST_RUNTIME_ENV)

    migrator_user = (migrator_parsed.username or "").strip()
    runtime_user = (runtime_parsed.username or "").strip()
    if migrator_user.lower() == runtime_user.lower():
        raise PgTestConfigError(
            f"{PG_TEST_MIGRATOR_ENV} and {PG_TEST_RUNTIME_ENV} must use distinct roles."
        )

    return ValidatedPgTestConfig(
        migrator_url=migrator_raw.strip(),
        runtime_url=runtime_raw.strip(),
        migrator_user=migrator_user,
        runtime_user=runtime_user,
        host=ALLOWED_PG_TEST_HOST,
        port=ALLOWED_PG_TEST_PORT,
        database=ALLOWED_PG_TEST_DATABASE,
    )


def run_failure_safe_cleanup(
    steps: Sequence[tuple[str, Callable[[], None]]],
    *,
    primary_exc: BaseException | None = None,
    suppress_raise_if_test_failed: bool = False,
    report: Any = None,
) -> None:
    """Execute all ordered cleanup steps without masking the original test exception."""
    cleanup_errors: list[tuple[str, BaseException]] = []
    for step_name, fn in steps:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 - preserve all cleanup diagnostics
            cleanup_errors.append((step_name, exc))

    if primary_exc is not None:
        for step_name, exc in cleanup_errors:
            primary_exc.add_note(
                f"[teardown failure in '{step_name}'] {type(exc).__name__}: {exc}"
            )
        raise primary_exc

    if cleanup_errors:
        if suppress_raise_if_test_failed:
            diag = "\n".join(
                f"[teardown failure in '{step_name}'] {type(exc).__name__}: {exc}"
                for step_name, exc in cleanup_errors
            )
            if report is not None and hasattr(report, "sections"):
                report.sections.append(("pg_teardown_diagnostics", diag))
            warnings.warn(
                f"PostgreSQL teardown encountered errors after test failure:\n{diag}",
                RuntimeWarning,
                stacklevel=2,
            )
            return

        first_name, first_exc = cleanup_errors[0]
        first_exc.add_note(f"[teardown failure in '{first_name}']")
        for step_name, exc in cleanup_errors[1:]:
            first_exc.add_note(
                f"[additional teardown failure in '{step_name}'] {type(exc).__name__}: {exc}"
            )
        raise first_exc
