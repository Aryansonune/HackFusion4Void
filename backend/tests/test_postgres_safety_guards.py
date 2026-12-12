"""SQLite-compatible unit tests for PostgreSQL integration safety guards."""

from types import SimpleNamespace

import pytest

from tests.pg_test_guards import (
    PG_TEST_MIGRATOR_ENV,
    PG_TEST_RUNTIME_ENV,
    PgTestConfigError,
    reject_parallel_xdist,
    resolve_pg_test_urls,
    run_failure_safe_cleanup,
)

_MIG_SECRET = "MigSecret_DoNotLeak_99"
_RUN_SECRET = "RunSecret_DoNotLeak_88"


def _valid_pair() -> dict[str, str]:
    return {
        PG_TEST_MIGRATOR_ENV: f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test",
        PG_TEST_RUNTIME_ENV: f"postgresql+psycopg://grs_app_runtime:{_RUN_SECRET}@127.0.0.1:55432/grievance_test",
    }


def _assert_no_secrets_leaked(text: str) -> None:
    assert _MIG_SECRET not in text
    assert _RUN_SECRET not in text


def test_valid_pg_test_urls_accepted_and_repr_redacted() -> None:
    cfg = resolve_pg_test_urls(_valid_pair())
    assert cfg is not None
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 55432
    assert cfg.database == "grievance_test"
    assert cfg.migrator_user == "grs_migrator"
    assert cfg.runtime_user == "grs_app_runtime"
    _assert_no_secrets_leaked(repr(cfg))


def test_missing_vs_half_configured_pg_test_urls() -> None:
    assert resolve_pg_test_urls({}) is None

    only_mig = {PG_TEST_MIGRATOR_ENV: _valid_pair()[PG_TEST_MIGRATOR_ENV]}
    with pytest.raises(PgTestConfigError, match="must be configured together"):
        resolve_pg_test_urls(only_mig)

    only_run = {PG_TEST_RUNTIME_ENV: _valid_pair()[PG_TEST_RUNTIME_ENV]}
    with pytest.raises(PgTestConfigError, match="must be configured together"):
        resolve_pg_test_urls(only_run)

    with pytest.raises(PgTestConfigError, match="whitespace-only"):
        resolve_pg_test_urls({PG_TEST_MIGRATOR_ENV: "   "})


@pytest.mark.parametrize(
    "bad_db",
    [
        "grievance_verify",
        "postgres",
        "template0",
        "template1",
        "grievance_dev",
        "grievance",
        "grievance_test_extra",
        "",
    ],
)
def test_rejects_non_grievance_test_databases(bad_db: str) -> None:
    env = _valid_pair()
    env[PG_TEST_MIGRATOR_ENV] = (
        f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/{bad_db}"
    )
    with pytest.raises(PgTestConfigError, match="grievance_test") as exc_info:
        resolve_pg_test_urls(env)
    _assert_no_secrets_leaked(str(exc_info.value))


@pytest.mark.parametrize(
    ("bad_url", "expected_match"),
    [
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@localhost:55432/grievance_test",
            "127.0.0.1",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@10.0.0.5:55432/grievance_test",
            "127.0.0.1",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:5432/grievance_test",
            "55432",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1/grievance_test",
            "55432",
        ),
        (
            f"postgresql://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test",
            "postgresql\\+psycopg",
        ),
        (
            "sqlite:///./local.db",
            "postgresql\\+psycopg",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test?sslmode=disable",
            "query parameters",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test?",
            "query parameters",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test#frag",
            "fragments",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test#",
            "fragments",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@127.0.0.1:55432/grievance_test;foo",
            "grievance_test",
        ),
        (
            f"postgresql+psycopg://postgres:{_MIG_SECRET}@127.0.0.1:55432/grievance_test",
            "postgres",
        ),
        (
            f"postgresql+psycopg://POSTGRES:{_MIG_SECRET}@127.0.0.1:55432/grievance_test",
            "postgres",
        ),
        (
            "postgresql+psycopg://grs_migrator@127.0.0.1:55432/grievance_test",
            "password",
        ),
        (
            f"postgresql+psycopg://grs_migrator:{_MIG_SECRET}@[bad-ipv6:55432/grievance_test",
            "malformed",
        ),
    ],
)
def test_rejects_bad_hosts_ports_schemes_queries_fragments_roles_and_malformed_urls(
    bad_url: str,
    expected_match: str,
) -> None:
    env = _valid_pair()
    env[PG_TEST_MIGRATOR_ENV] = bad_url
    with pytest.raises(PgTestConfigError, match=expected_match) as exc_info:
        resolve_pg_test_urls(env)
    _assert_no_secrets_leaked(str(exc_info.value))


def test_rejects_mismatched_target_or_duplicate_roles() -> None:
    mismatch_db = _valid_pair()
    mismatch_db[PG_TEST_RUNTIME_ENV] = (
        f"postgresql+psycopg://grs_app_runtime:{_RUN_SECRET}@127.0.0.1:55432/grievance_verify"
    )
    with pytest.raises(PgTestConfigError, match="grievance_test") as exc_info:
        resolve_pg_test_urls(mismatch_db)
    _assert_no_secrets_leaked(str(exc_info.value))

    dup_role = _valid_pair()
    dup_role[PG_TEST_RUNTIME_ENV] = (
        f"postgresql+psycopg://grs_migrator:{_RUN_SECRET}@127.0.0.1:55432/grievance_test"
    )
    with pytest.raises(PgTestConfigError, match="distinct roles") as exc_info:
        resolve_pg_test_urls(dup_role)
    _assert_no_secrets_leaked(str(exc_info.value))


def test_rejects_parallel_pytest_xdist_execution() -> None:
    reject_parallel_xdist(config=SimpleNamespace(), environ={})

    with pytest.raises(PgTestConfigError, match="pytest-xdist"):
        reject_parallel_xdist(config=SimpleNamespace(), environ={"PYTEST_XDIST_WORKER": "gw0"})

    with pytest.raises(PgTestConfigError, match="pytest-xdist"):
        reject_parallel_xdist(
            config=SimpleNamespace(workerinput={"workerid": "gw1"}),
            environ={},
        )


def test_failure_safe_cleanup_preserves_original_exception_and_runs_all_steps() -> None:
    executed: list[str] = []
    primary = AssertionError("Original test failure must survive teardown.")

    def _step1() -> None:
        executed.append("workers")
        raise RuntimeError("worker cleanup error")

    def _step2() -> None:
        executed.append("dispose")

    def _step3() -> None:
        executed.append("advisory_unlock")
        raise RuntimeError("unlock error")

    with pytest.raises(AssertionError, match="Original test failure") as exc_info:
        run_failure_safe_cleanup(
            [("workers", _step1), ("dispose", _step2), ("advisory_unlock", _step3)],
            primary_exc=primary,
        )

    assert executed == ["workers", "dispose", "advisory_unlock"]
    notes = "\n".join(getattr(exc_info.value, "__notes__", []))
    assert "worker cleanup error" in notes
    assert "unlock error" in notes


def test_failure_safe_cleanup_raises_when_clean_test_has_teardown_failure() -> None:
    executed: list[str] = []

    def _step1() -> None:
        executed.append("truncate")
        raise RuntimeError("truncate failed")

    def _step2() -> None:
        executed.append("advisory_unlock")

    with pytest.raises(RuntimeError, match="truncate failed") as exc_info:
        run_failure_safe_cleanup(
            [("truncate", _step1), ("advisory_unlock", _step2)],
            primary_exc=None,
        )

    assert executed == ["truncate", "advisory_unlock"]
    assert "[teardown failure in 'truncate']" in "\n".join(exc_info.value.__notes__)


def test_failure_safe_cleanup_suppresses_raise_after_call_failure_with_report_and_warning() -> None:
    executed: list[str] = []
    fake_report = SimpleNamespace(failed=True, sections=[])

    def _step1() -> None:
        executed.append("truncate")
        raise RuntimeError("post-test truncate lock timeout")

    def _step2() -> None:
        executed.append("advisory_unlock")
        raise OSError("unlock socket closed")

    def _step3() -> None:
        executed.append("dispose")

    with pytest.warns(RuntimeWarning, match="PostgreSQL teardown encountered errors") as caught:
        run_failure_safe_cleanup(
            [("truncate", _step1), ("advisory_unlock", _step2), ("dispose", _step3)],
            primary_exc=None,
            suppress_raise_if_test_failed=True,
            report=fake_report,
        )

    assert executed == ["truncate", "advisory_unlock", "dispose"]
    assert len(caught) == 1
    warning_text = str(caught[0].message)
    assert "post-test truncate lock timeout" in warning_text
    assert "unlock socket closed" in warning_text
    assert len(fake_report.sections) == 1
    title, body = fake_report.sections[0]
    assert title == "pg_teardown_diagnostics"
    assert "RuntimeError: post-test truncate lock timeout" in body
    assert "OSError: unlock socket closed" in body


def test_failure_safe_cleanup_suppression_without_report_object_emits_warning() -> None:
    executed: list[str] = []

    def _step1() -> None:
        executed.append("final_truncate")
        raise RuntimeError("final truncate failed")

    def _step2() -> None:
        executed.append("close_lock_conn")

    with pytest.warns(RuntimeWarning, match="final truncate failed"):
        run_failure_safe_cleanup(
            [("final_truncate", _step1), ("close_lock_conn", _step2)],
            primary_exc=None,
            suppress_raise_if_test_failed=True,
            report=None,
        )

    assert executed == ["final_truncate", "close_lock_conn"]
