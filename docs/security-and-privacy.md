# Security and Privacy Architecture

> **Status:** Phase 1 Baseline (design contract; implementation begins in later phases after inspecting verified datasets and policies).

## 1. Core Governance Invariant

- **Deterministic Policy Enforcement Separate from LLM Decisions:**
  - LLMs may assist with structuring, translation/normalization, and candidate categorization.
  - Hard governance rules—sensitivity classification escalations, identity-hiding enforcement, human-review locks, and auto-closure prohibitions—must be enforced deterministically in backend code (`AI_SYSTEM` proposals never override deterministic backend policy guards).

## 2. Multi-Layer Privacy Protection

Regex or pattern matching alone **does not guarantee complete PII protection** (for example, contextual identifiers, names in Hindi/Marathi/English transliteration, or narrative clues can bypass static regexes). Therefore, privacy protection is designed across four layers:

1. **External LLM Requests:**
   - Minimize and sanitize payloads before external model invocation (deterministic masking + structured field exclusion where identity-hiding applies).
   - Never transmit protected identity vault fields to external LLM providers.
2. **Observability (Langfuse & Application Logs):**
   - Scrub sensitive fields and PII before emitting traces or structured logs.
   - Never expose raw chain-of-thought to citizens or store unredacted citizen identity data in observability spans.
3. **Storage Isolation:**
   - Separate protected citizen identity attributes from operational/searchable grievance text and vector embeddings when identity-hiding policies apply.
4. **Role-Based Data Access (RBAC):**
   - Enforce view-level projections on the backend so citizens, standard officers, and authorized sensitive-case reviewers receive only fields permitted by their role.

## 3. Auditability & Safe Notifications

- Every automated action is recorded in an immutable audit log under actor `AI_SYSTEM`.
- All notifications in this system are **simulated only**; no real emails, SMS, WhatsApp messages, or government dispatches are ever triggered.

## 4. Phase 3 Increment 1 Authentication & Abuse Protection Controls

- **Admin Password Minimum:** Initial Admin bootstrap (`app.cli.bootstrap_admin`), Admin creation (`POST /api/v1/admin/users`), and Admin password rotation (`POST /api/v1/auth/change-password`) enforce a **12-character minimum** (128-character maximum). Standard Citizen/Officer passwords require 8–128 characters. Promoting existing accounts to `ADMIN` via `PATCH /api/v1/admin/users/{user_id}` is blocked until forced password rotation is implemented.
- **Single-Process Abuse Protection:** `/api/v1/auth/login` (enforcing both an aggregate per-IP limit and a targeted per-IP + normalized-email limit) and `/api/v1/auth/register` (keyed by client IP) apply bounded in-memory sliding-window rate limiters alongside a `threading.BoundedSemaphore` capping concurrent Argon2 hashing/verification slots. This protects a single backend process and **is not a distributed production rate limiter**. `X-Forwarded-For` is ignored unless the direct peer matches configured `trusted_proxy_ips`.

## 5. Phase 3 Increment 3 Grievance Immutability & Database Role Boundaries

- **Submission Snapshot & Immutability Triggers:** Migration `0003_phase3_grievances` installs `BEFORE UPDATE` and `BEFORE DELETE` triggers on `grievances` (PL/pgSQL on PostgreSQL and `RAISE(ABORT, ...)` on SQLite) blocking deletions and preventing updates to immutable submission, ownership, Category Master policy snapshot, anchored UTC `created_at` / `sla_due_at`, and idempotency fields while allowing authorized Increment 4 lifecycle updates (`department_id`, `status`, `priority`, `resolution_actor`, `ai_auto_closed`, `resolution_summary`, `updated_at`, `resolved_at`, `closed_at`, `reopened_count`).
- **Runtime Database Ownership & Privileges (PostgreSQL):** Database triggers alone cannot protect against superusers or table owners (`ALTER TABLE ... DISABLE TRIGGER`). Alembic migrations must run under a dedicated migration/owner role, while the runtime FastAPI backend must connect as a **non-owner** database role granted only `SELECT`, `INSERT`, and `UPDATE` on `grievances` (with no `DELETE`, `TRUNCATE`, `ALTER`, or table ownership).
- **Verification Boundary:** SQLite test runs verify schema `CHECK` constraints, `FOREIGN KEY` restrictions, `UNIQUE` idempotency enforcement, and SQLite immutability triggers. Live PostgreSQL trigger enforcement, `CHECK`/`FOREIGN KEY`/`UNIQUE` contention, and non-owner least-privilege runtime boundaries (`grs_app_runtime`) are verified by the opt-in PostgreSQL integration tests in `backend/tests/test_postgres_integration.py` against the isolated `grievance_test` database.

## 6. Phase 3 Increment 4 Assignment Isolation, Append-Only History & Identity Masking

- **Assignment Provenance & Single Active Assignment:** `grievance_assignments` enforces at most one active assignment per grievance via partial unique index `uq_grievance_assignments_one_active`. Reassignments and revocations terminate the prior assignment (`is_active = False`, `ended_at`, `ended_reason`) and create a new record, while triggers block deletions, immutable provenance edits, and any update to terminated (`is_active = False`) rows.
- **Append-Only Status History & Outcome Preservation:** `grievance_status_history` blocks all `UPDATE` and `DELETE` statements via PostgreSQL and SQLite triggers. Verbatim resolution/rejection outcomes (`outcome_summary`, `outcome_actor`, `outcome_at`) are preserved on `RESOLVED` and `REJECTED` history rows even if a disputed grievance is reopened (`DISPUTED -> REOPENED`). Runtime PostgreSQL roles should hold `SELECT` and `INSERT` only on `grievance_status_history`.
- **Identity-Hiding & Sensitive-Case Controls:**
  - Ordinary list endpoints (`GET /api/v1/officer/grievances`, `GET /api/v1/admin/grievances`) omit `complaint_text`.
  - Protected grievances (`policy_sensitive` or `policy_identity_hiding`) can only be assigned to active officers in the target department with `can_handle_sensitive = True`.
  - When `policy_identity_hiding = True`, `citizen_user_id` and citizen `actor_user_id` in status history are masked (`null`) for **both** `OFFICER` and `ADMIN` views.
  - Citizen history views strictly omit `internal_note` and staff `user_id` values.
- **Global Lock Order & Concurrency Boundary:** All Increment 4 write transactions follow the global PostgreSQL lock order `users` (`user_id ASC`) -> `grievances` (`grievance_id ASC`) -> `grievance_assignments` (`assignment_id ASC`) using `SELECT ... FOR UPDATE` on PostgreSQL, and capture the actor's `token_version` before `_discard_clean_read_tx()`/`_lock_users()` so stale sessions are rejected with `401` (`AUTH_TOKEN_REJECTED`, `reason_code="stale_token_version"`) under user locks (enforced across all five lifecycle mutation services as well as `admin_update_user` and protected reads). Live PostgreSQL integration tests (`backend/tests/test_postgres_integration.py`, Tests 6–9 and 12) verify two-connection `SELECT ... FOR UPDATE` row-lock serialization and unique-index contention on `grievance_test` for concurrent assignments/reassignments, assignment vs. officer deactivation, concurrent lifecycle transitions, concurrent idempotency races, protected-read TOCTOU locking, and stale-token lifecycle races behind password rotation; SQLite tests continue to use process-local test serialization (`sqlite_write_lock`). These targeted two-worker tests do not claim exhaustive proof of every possible production concurrency schedule or multi-instance load pattern.

## 7. Phase 3 Increment 5 Append-Only Audit Logs, Protected-Read Locking & Metadata Governance

- **Allowlisted Event Schemas & Deterministic Summaries:** `audit_logs` rejects unknown keys (`extra="forbid"`), unregistered actions, unapproved FastAPI `route_name` values, unapproved `agent_name` identifiers, and unconfigured `model_name` entries (`approved_audit_model_names`), while bounding metadata depth (`<= 3`), key count (`<= 24`), string length (`<= 256`), and UTF-8 JSON size (`<= 4096` bytes). `summary` text is rendered exclusively from fixed `(action, outcome)` templates using allowlisted metadata fields—never caller-supplied text or exception messages.
- **Server-Controlled Correlation ID:** Pure ASGI `CorrelationIdMiddleware` generates a fresh server-side UUIDv4 for every HTTP request (`audit_logs.correlation_id` and response `X-Request-ID`) and ignores client-provided `X-Request-ID` headers to prevent spoofing and CRLF/log injection.
- **Atomic Success vs. Isolated Failure Auditing:**
  - Successful business mutations persist their `SUCCESS` `AuditLog` inside the same database transaction (`db.flush()` on new parent rows prior to audit insertion); rollbacks abort both business state and audit insertion atomically.
  - Business-operation failures (including `IntegrityError` rollbacks in `submit_grievance`, lifecycle transition services, and `admin_update_user`) roll back dirty state and exit SQLite's non-reentrant lock (`sqlite_write_lock`) before `record_business_failure_audit` persists a clean `FAILURE`/`DENIED` row using strictly primitive pre-captured metadata.
  - Pre-mutation security denials (`401` revoked/stale signed JWTs, `403` RBAC, threshold-gated `429` rate limits) isolate failures cleanly and preserve primary HTTP denial responses. Unauthenticated missing-bearer and malformed/unsigned JWT requests are intentionally excluded to prevent unauthenticated DB-write flooding.
- **Protected-Read TOCTOU & Eager DTO Materialization:** Protected detail reads (`policy_sensitive` or `policy_identity_hiding`) follow `users -> grievances -> grievance_assignments` row locks, revalidate active eligibility and `token_version` under locks, eagerly materialize frozen Pydantic response DTOs before commit (performing zero post-commit ORM queries even under `expire_on_commit=True`), and commit `PROTECTED_GRIEVANCE_ACCESSED` fail-closed (`503` with zero protected payload returned on audit failure).
- **Retention Classification, Identity Masking & DB Role Boundary:**
  - `retention_class` (`STANDARD` / `PROTECTED`) derives deterministically from grievance policy (`policy_sensitive OR policy_identity_hiding`), governance escalations (`GRIEVANCE_DISPUTED`, `GRIEVANCE_ADJUDICATED`, `GRIEVANCE_ASSIGNMENT_REVOKED`, `PROTECTED_GRIEVANCE_ACCESSED`, `AI_ACTION_BLOCKED`), and security-governance actions, backed by `CHECK ((is_identity_protected IS FALSE) OR (retention_class = 'PROTECTED'))`. Configured retention windows (`audit_log_retention_days`, `audit_log_protected_retention_days`) are operational policy defaults, not legal guarantees.
  - `GET /api/v1/admin/audit-logs*` is `ADMIN`-only, masks `actor_user_id = None` when `is_identity_protected = True`, and excludes identity-protected rows from `?actor_user_id=` filters to prevent unmasking oracles.
  - Migration `0005_phase3_audit_logs` installs `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_logs` (ordinary single table; no partitioning claimed). Runtime PostgreSQL roles must hold `SELECT, INSERT` only on `audit_logs`; triggers alone do not protect against table owners or PostgreSQL superusers. Live PostgreSQL `JSONB` persistence/containment, append-only triggers, runtime least-privilege boundaries, transaction rollback atomicity, and multi-connection concurrency are verified in the opt-in PostgreSQL integration suite (`backend/tests/test_postgres_integration.py`, Tests 1–12).

## 8. Phase 3 PostgreSQL Verification & Test Execution

- **Verified Live PostgreSQL Coverage (`backend/tests/test_postgres_integration.py`, Tests 1–12):**
  - Dual-role preflight (`grs_migrator` owner vs. non-superuser `grs_app_runtime`), session advisory locking (`pg_try_advisory_lock`), Alembic head `0005_phase3_audit_logs`, and `(20, 30, 800)` synthetic catalog presence (Test 1).
  - Real PostgreSQL `JSONB` persistence, containment queries, and all 9 `audit_logs` `CHECK` constraints (Test 2).
  - Append-only `UPDATE`/`DELETE`/`TRUNCATE` blocks under `grs_app_runtime` (`42501`) and PL/pgSQL triggers (`P0001`) under `grs_migrator`, alongside legitimate mutable `grievances` lifecycle updates (Test 3).
  - Runtime least-privilege boundaries (denied `CREATE`, `alembic_version`, catalog writes, immutable columns, `DELETE`; permitted `SELECT`, `INSERT`, column-level `UPDATE`s, `SELECT ... FOR UPDATE`, `UPDATE ... RETURNING`) (Test 4).
  - Real PostgreSQL `23514` constraint rollback atomicity with clean post-rollback `record_business_failure_audit` persistence and zero `25P02` aborted-transaction residue (Test 5).
  - Two-connection concurrency serialization for assignments/reassignments vs. officer deactivation, lifecycle transition races, `uq_grievances_citizen_idempotency_key` (`23505`) duplicate/conflict recovery, and protected-read TOCTOU `pg_locks` contention vs. clearance revocation (`401`) and reassignment (`404`) (Tests 6–9).
  - FastAPI `TestClient(app)` end-to-end HTTP lifecycle workflow executing strictly under `grs_app_runtime` (Test 10).
  - Real PostgreSQL `23514` `IntegrityError` inside `admin_update_user` rolling back business/revocation mutations cleanly and persisting `ADMIN_USER_UPDATED` (`FAILURE`, `outcome_reason="db_error"`) with session reuse (Test 11).
  - Two-connection PostgreSQL `pg_locks` contention confirming stale `token_version` rejection (`401`, `AUTH_TOKEN_REJECTED` `stale_token_version`) on concurrent lifecycle mutations behind `change_user_password` (Test 12).
- **Explicit Scope Boundaries (Not Independently Verified by These Tests):**
  - Automated tests on a single local PostgreSQL 18.7 instance (`grievance_test`) with two concurrent worker threads do not exhaustively prove multi-worker horizontal scaling, distributed rate limiting, high-concurrency throughput limits, or production operational backups/monitoring.
  - Phase 4 Agentic AI, pgvector embeddings, and RAG retrieval remain unimplemented and untested.
- **Test Commands (from `backend/`):**
  - **Default SQLite & Safety-Guard Suite** (with `PG_TEST_MIGRATOR_URL` and `PG_TEST_RUNTIME_URL` unset; all 12 PostgreSQL integration tests skip safely):
    ```powershell
    .\.venv\Scripts\python.exe -m pytest -q
    ```
  - **Opt-In Live PostgreSQL Integration Suite** (requires explicit opt-in credentials via `PG_TEST_MIGRATOR_URL` and `PG_TEST_RUNTIME_URL` targeting strictly `127.0.0.1:55432/grievance_test` with no URL query strings or fragments, validated by `backend/tests/pg_test_guards.py` and supplied via an interactive `getpass()` runner or ephemeral child environment variables):
    ```powershell
    .\.venv\Scripts\python.exe -m pytest tests/test_postgres_integration.py -v
    ```
  - **Known Non-Blocking Warning:** Both test suites currently emit one existing `StarletteDeprecationWarning` from `fastapi/testclient.py` (`Using httpx with starlette.testclient is deprecated; install httpx2 instead.`).
