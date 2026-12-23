# Comprehensive Project Audit — Agentic AI Grievance Redressal System
## Complete Journey Audit: Phase 1, Phase 2, Phase 3, Phase 4, Phase 4.1, and Phase 4.2

- **Audit Date:** 2026-12-13
- **Repository:** `grievance-redressal-system`
- **Git Branch & Baseline HEAD:** `main` @ `6f6e67640fa1ee0a83b291034810678039e614ae` (`feat: complete Phase 3 security, lifecycle, and audit logging`)
- **Working-Tree State at Refresh:** Uncommitted Phase 4.1, Phase 4.2, and **Findings A, B, and C** implementation (`21` modified tracked files + `42` untracked files including `backend/app/ai/`, `backend/app/api/v1/intake.py`, `backend/app/models/intake_draft.py`, `backend/app/schemas/intake.py`, `backend/app/services/intake_service.py`, `0006_phase4_intake_drafts.py`, `ADR 0003`, `ADR 0004`, Phase 4 tests, frontend components, and 2 temporary PG helper scripts). Phase 4.3 has **NOT** started.
- **Audit Mode:** Strictly read-only evidence inspection (zero mutations to source code, migrations, databases, or Git history)

---

## Status Classification Key

This audit strictly distinguishes code existence from runtime proof, mock-provider verification from live-provider validation, and implemented scope from roadmap intent:

- **`COMPLETE`** — Implemented and verified with sufficient offline/integration evidence matching all invariants.
- **`IMPLEMENTED, NOT FULLY VERIFIED`** — Production code and unit/mocked tests exist, but live external provider, live PostgreSQL end-to-end, or full operational verification is incomplete.
- **`PARTIALLY IMPLEMENTED`** — Core design or partial surface exists, but required capabilities are missing.
- **`PLANNED`** — Documented in ADRs, schemas, or plans, with no operational implementation yet.
- **`UNVERIFIED`** — Historical claim or metric whose raw execution log is absent from repository artifacts or whose target check failed on latest inspection.
- **`BLOCKED`** — Execution cannot currently complete due to a confirmed runtime or environmental blocker.

---

## Table of Contents

1. [Executive Summary & Phase Completion Matrix](#1-executive-summary--phase-completion-matrix)
2. [Phase-by-Phase Technical Audit](#2-phase-by-phase-technical-audit)
   - [2.1 Phase 1 — Project Foundation](#21-phase-1--project-foundation)
   - [2.2 Phase 2 — Dataset & Database Foundation](#22-phase-2--dataset--database-foundation)
   - [2.3 Phase 3 — Core Backend, Security, Lifecycle & Audit Logging](#23-phase-3--core-backend-security-lifecycle--audit-logging)
   - [2.4 Phase 4 — Overall AI Architecture & Roadmap](#24-phase-4--overall-ai-architecture--roadmap)
   - [2.5 Phase 4.1 — AI Core, Contracts & Foundation](#25-phase-41--ai-core-contracts--foundation)
   - [2.6 Phase 4.2 — Multilingual Voice & Text Conversational Intake](#26-phase-42--multilingual-voice--text-conversational-intake)
3. [Database & Security Architecture Audit](#3-database--security-architecture-audit)
4. [Testing & Verification Audit Matrix](#4-testing--verification-audit-matrix)
5. [Development Journey & Problem-Solving History](#5-development-journey--problem-solving-history)
6. [Git & Working-Tree Audit](#6-git--working-tree-audit)
7. [End-to-End Architecture & Lifecycle Walkthrough](#7-end-to-end-architecture--lifecycle-walkthrough)
8. [Known Limitations, Technical Debt & Concrete Risks](#8-known-limitations-technical-debt--concrete-risks)
9. [Current Status, Phase 4.3 Readiness & Next Steps](#9-current-status-phase-43-readiness--next-steps)
10. [Follow-Up Audit Correction & Finding Validation (Phase 4.2)](#10-follow-up-audit-correction--finding-validation-phase-42)

---

## 1. Executive Summary & Phase Completion Matrix

Over six architectural increments (Phases 1–3 committed; Phases 4.1–4.2 staged in the working tree), the **Agentic AI Grievance Redressal System** evolved from a minimal `/health` FastAPI + Vite React skeleton into a governance-first civic backend with **36 HTTP endpoints**, **6 Alembic migrations** managing **10 application tables**, dual-dialect PostgreSQL 18.7 / SQLite immutability triggers, deterministic policy snapshots, Argon2id/JWT RBAC, append-only security auditing, a provider-independent AI gateway, and a 10-language text/voice conversational intake workspace.

Crucially, the repository separates **deterministic governance** (`category_policy.py`, database `CHECK` constraints, immutability triggers, RBAC, explicit citizen confirmation) from **probabilistic AI assistance** (`LLMGateway`, `SpeechGateway`, `IntakeDraft`). No AI component can directly create a `grievances` record, override Category Master sensitivity/identity-hiding locks, assign officers, or close/reject complaints.

At the same time, an honest audit highlights key boundaries:
- **Live external AI (`GEMINI_API_KEY`), real noisy rural audio, browser E2E, and production deployment are NOT VERIFIED**; all Phase 4.1 and 4.2 checks run against deterministic mocks (`MockLLMProvider`, `MockSpeechProvider`) or mocked `google-genai` SDK clients.
- **Live PostgreSQL integration suite (Tests 1–15) passed in a user-executed run on `grievance_test`** (`15 passed, 0 failed, 0 skipped in 13.80s`, `Exit code: 0`), including Test 15 (`test_pg_phase42_concurrent_intake_confirmation_atomic`) verifying Finding A's atomic confirmation lock. Separately, the offline SQLite backend suite reported `168` collected (`153 passed, 15 skipped, 0 failed, 0 errors`).
- **Frontend coverage (`AuthPanel.tsx`, `IntakeWorkspace.tsx`) only covers Citizen auth and new intake drafts**, leaving draft resumption, Citizen grievance tracking/disputes, and Officer/Admin dashboards API-only.

| Phase | Scope | Implementation Status | Verification Status | Final Assessment |
|---|---|---|---|---|
| **Phase 1** | Foundation skeleton, stack, CORS, `/health`, baseline docs | `COMPLETE` | `COMPLETE` (`test_health.py`, build baseline) | Stable core retained. |
| **Phase 2** | Synthetic CSVs, pre-insert validator, idempotent loader, `category_policy.py`, `0001` | `COMPLETE` | `COMPLETE` (SQLite tests + PG `20/30/800` verified) | Authoritative deterministic policy foundation in active use. |
| **Phase 3 (Inc 1–5)** | Auth/RBAC, catalog APIs, grievances/idempotency, assignments/lifecycle, audit logs, `0002`–`0005` | `COMPLETE` | `COMPLETE` (Committed `6f6e676`; PG 1–12 + re-verified inside 15/15 PG run) | Production-grade single-process governance core; rate limiter is single-process only. |
| **Phase 4.1** | AI Core, contracts, `LLMGateway`, Gemini/Mock adapters, PII redaction, prompt registry, audit bridge | `IMPLEMENTED, NOT FULLY VERIFIED` (Uncommitted) | `IMPLEMENTED, NOT FULLY VERIFIED` (Offline unit/mock tests + PG Test 13 passed in user-executed 15/15 PG run; live Gemini API NOT VERIFIED) | Sound modular foundation; telemetry records are request-scoped in-memory only; Langfuse absent. |
| **Phase 4.2** | Multilingual (10 langs) + voice intake, speech gateway, `0006`, draft/confirm API, React UI + Findings A–C | `IMPLEMENTED, NOT FULLY VERIFIED` (Uncommitted) | `IMPLEMENTED, NOT FULLY VERIFIED` (Offline backend `153 passed / 15 skipped` + Vitest `7/7` + user-executed `15/15` PG run; live ASR/LLM & browser E2E NOT VERIFIED) | Findings A, B, and C implemented & verified (uncommitted); non-WAV duration check remains byte-bounded. |
| **Phase 4.3–4.12** | RAG (`pgvector`), Policy/Routing/Duplicate/Investigation/Resolution/Comms Agents, LangGraph, SLA, Eval | `PLANNED` (Not Started) | `PLANNED` | Reserved schemas/enums exist in `audit_log.py` / `audit.py`; `pgvector` unavailable on PG 18.7 / `.venv`. |

---

## 2. Phase-by-Phase Technical Audit

### 2.1 Phase 1 — Project Foundation

- **Commit:** `cb13cad83c849f769996da2dc92ae62b5ec7fd81` (`chore: initialize Phase 1 foundation`, 31 files, 2,547 insertions).
- **Original Objective:** Establish a low-RAM (`8 GB` laptop constraint per [ADR 0001](../../docs/architecture-decisions/0001-foundation-and-stack.md#L8)), ₹0-budget monorepo with clean backend/frontend separation, pinned dependencies, baseline documentation, and non-DB `/health` verification.
- **Backend Stack (`backend/requirements.txt`):** Python `3.12.3` (`.venv`), `fastapi==0.167.0`, `uvicorn[standard]==0.56.0`, `pydantic-settings==2.16.4`, `pytest==9.2.0`, `httpx==0.29.0`. Later phases added `sqlalchemy==2.0.59`, `alembic==1.20.1`, `psycopg[binary]==3.3.10` (Phase 2), `PyJWT==2.15.1`, `pwdlib==0.4.2`, `argon2-cffi==25.1.0` (Phase 3), and `google-genai==3.9.0`, `python-multipart==0.0.34` (Phase 4.1–4.2).
- **Frontend Stack (`frontend/package.json`):** React `^19.3.1`, TypeScript `~7.0.2`, Vite `^8.4.0`, `oxlint ^1.94.0` (later extended with Vitest `^5.1.2`, `@testing-library/react ^16.3.3`, `jsdom ^29.1.1`). Selected for minimal RAM footprint and compile-time contract checks (`ADR 0001`).
- **Configuration & Health (`backend/app/config.py`, `backend/app/main.py`):**
  - `Settings(BaseSettings)` loads `.env` from repository root (`ROOT_DIR = Path(__file__).resolve().parents[2]`, `extra="ignore"`).
  - `GET /health` ([main.py](../../backend/app/main.py#L75-L82)) stays completely independent of `DATABASE_URL` and `JWT_SECRET_KEY` (verified by [test_health.py](../../backend/tests/test_health.py) and [test_db_models_and_migrations.py](../../backend/tests/test_db_models_and_migrations.py#L27-L38)).
  - `CORSMiddleware` ([main.py](../../backend/app/main.py#L40-L47)) configures explicit origins (`cors_origins = ["http://localhost:5173"]`), `allow_credentials=False`, methods `["GET", "POST", "PATCH", "OPTIONS"]`, headers `["Authorization", "Content-Type", "Idempotency-Key"]`, and exposes `X-Request-ID`.
- **What Remained Unchanged vs. Extended:**
  - *Unchanged conceptually:* Lazy engine initialization, `/health` zero-DB guarantee, `ADR 0001` stack choices.
  - *Extended:* `config.py` grew from 24 lines to 97 lines (DB, JWT, rate limits, Argon2 semaphore, audit retention/models, AI Core, Speech/Intake); `main.py` added `lifespan` engine disposal, `CorrelationIdMiddleware`, `Argon2ConcurrencyExceededError` handler, and 9 API routers; `frontend/` transformed from static Vite starter template (`App.tsx`) into the Phase 4.2 intake workspace (`vite.config.ts` adding `/api` and `/health` dev proxy to `127.0.0.1:8000`).
- **Stale Artifacts:** [README.md](../../README.md#L5) still displays `Current Status: Phase 2 (Dataset Integration & Database Foundation)` while line 3 names `pgvector`, `LangGraph`, and `Langfuse` (none of which are implemented yet). [docs/security-and-privacy.md](../../docs/security-and-privacy.md#L3) still carries `Phase 1 Baseline` in its top banner despite containing Sections 4–10.

---

### 2.2 Phase 2 — Dataset & Database Foundation

- **Commit:** `d09ac4091ddc57444207eb74611d8b4ec0db3699` (`feat: add grievance database and dataset foundation`, 28 files).
- **Status:** `COMPLETE`.
- **Synthetic Dataset Provenance (`data/synthetic/`):**
  - `mock_grievance_history.csv` (**801 lines**, 800 records `GRV-00001`–`GRV-00800`, 20 columns including `data_origin`): original synthetic organizer CSV ([data/synthetic/README.md](../../data/synthetic/README.md#L7)).
  - `grievance_category_master.csv` (**31 lines**, 30 records `C001`–`C030`, 12 columns) & `department_directory.csv` (**21 lines**, 20 records `D001`–`D020`, 10 columns): reconstructed CSVs matching exact conversation records ([ADR 0002](../../docs/architecture-decisions/0002-phase2-database-and-dataset-foundation.md#L17)). All contacts are synthetic (`is_real_contact=False`, `.invalid` domains, `SYNTHETIC_DEMO`).
- **Validation & Dialect-Aware Idempotent Ingestion (`backend/app/ingestion/`):**
  - `validator.py`: Reads UTF-8 BOM (`utf-8-sig`), validates headers, non-blank keys, types, duplicate IDs, date ordering (`resolution_date >= submission_date`), `sla_days > 0`, and all three foreign keys **in memory before any DB write**.
  - `loader.py`: Uses SQLAlchemy dialect-specific `postgresql.insert(...).on_conflict_do_update(...)` (batch size `250`) and `sqlite.insert(...).on_conflict_do_update(...)` (batch size `40`) in strict parent-to-child order (`DepartmentDirectory` → `GrievanceCategoryMaster` → `MockGrievanceHistory`).
  - `cli.py`: Exposes `python -m app.ingestion.cli` with `--dataset-dir` and `--database-url`, executing cleanly inside `with session.begin():`.
- **Cross-Dialect DB Infrastructure (`backend/app/db/`):**
  - `base.py` enforces deterministic `NAMING_CONVENTION` (`ix_`, `uq_`, `ck_`, `fk_`, `pk_`).
  - `session.py` enables SQLite `PRAGMA foreign_keys=ON` on connect (`L40-L44`), `pool_pre_ping=True` for PostgreSQL (`L48`), `expire_on_commit=False` (`L53`), and process-local `sqlite_write_lock` via `sqlite_write_ctx()` (`L13-L18`).
- **Authoritative Deterministic Policy Engine ([category_policy.py](../../backend/app/services/category_policy.py)):**
  - Single source of truth reading `grievance_category_master` with zero hardcoded category IDs (`L40-L107`):
    ```python
    is_protected = bool(record.sensitive or record.identity_hiding)
    auto_close_allowed = bool(record.auto_resolution_allowed) and (not is_protected)
    requires_human_review = is_protected or (not auto_close_allowed)
    routing_mode = "HUMAN_REVIEW_REQUIRED" if requires_human_review else "STANDARD_ELIGIBLE"
    ```
  - `requires_human_review_clause()` (`L90-L97`) provides the exact matching SQL predicate so DB queries and Python evaluation never diverge.
  - `assert_auto_close_permitted()` (`L100-L107`) raises `PolicyViolationError` if a sensitive, identity-hiding, or human-review category is ever attempted for auto-closure.
- **Role in Downstream Architecture:** `department_directory` governs user/officer department membership and operational routing; `grievance_category_master` provides immutable submission-time policy snapshots (Phase 3) and candidate category allowlisting (Phase 4.2); `mock_grievance_history` provides the synthetic precedent corpus reserved for Phase 4.3 RAG.

---

### 2.3 Phase 3 — Core Backend, Security, Lifecycle & Audit Logging

Phase 3 spans four Git commits implementing 5 backend increments and **26 `/api/v1/*` HTTP endpoints** (27 total including `/health`).

#### A. Authentication, RBAC & User Management (Inc 1 & 2 — `d79deba`, `36a901a`) — `COMPLETE`
- **Password Security ([security.py](../../backend/app/core/security.py)):** Argon2id via `pwdlib.PasswordHash((Argon2Hasher(),))` (`L18`) bounded by `threading.BoundedSemaphore(argon2_max_concurrency=4)` with `0.25s` timeout (`L46-L63`, returning HTTP `429 Retry-After: 1` when saturated). `run_dummy_password_verify()` (`L81-L83`) prevents email-enumeration timing side channels on missing accounts.
- **Password Policy:** Citizens/Officers require 8–128 chars; Admin bootstrap (`bootstrap_admin.py`), Admin creation, and Admin password rotation require **12–128 chars** (`ADMIN_MIN_PASSWORD_LENGTH = 12`). Promoting an existing non-ADMIN account to `ADMIN` via `PATCH /api/v1/admin/users/{user_id}` is explicitly blocked (`auth_service.py:730`).
- **JWT & Live DB Validation (`security.py:86-142`, `deps.py:74-162`):**
  - HS256-only JWTs (`config.py:71-77`) requiring `sub`, `role`, `tv` (`token_version >= 1`), `type == "access"`, `iat`, `exp`, plus `jti` UUIDv4.
  - `get_current_user` validates JWT, queries live `User` from DB, and verifies `user.is_active`, `user.token_version == payload["tv"]`, and `user.role == payload["role"]`. Any revocation (password change, deactivation, role change, department change, sensitive clearance change) bumps `token_version`.
- **Single-Process Abuse Protection (`rate_limit.py`):** Bounded `OrderedDict` sliding-window limiters (`max_keys=10,000`): per-IP login (`30/60s`), per-(IP, normalized email) login (`10/60s`), and per-IP registration (`5/300s`). `extract_client_ip()` ignores `X-Forwarded-For` unless the direct peer IP matches `trusted_proxy_ips`, walking right-to-left skipping trusted hops (`L159-L190`). Documented explicitly as **single-process only**, not distributed.
- **Admin Governance (`auth_service.py:557-1056`):** Prevents Admin self-lockout (`is_active=False` or self-demotion) and protects the **last active ADMIN** by locking active Admin rows (`SELECT ... FOR UPDATE` in `user_id ASC` order when peeking an `ADMIN` target).
- **Catalog Projection APIs (`categories.py`, `departments.py`, `schemas/catalog.py`, `catalog_service.py`):** Role-projected responses strip `sensitive`, `identity_hiding`, `policy_note`, `auto_resolution_allowed`, demo contacts, and mock webhooks from `CITIZEN` views (`403` if a citizen tries filtering by `sensitive` or `identity_hiding`).

#### B. Grievance Submission & Idempotency (Inc 3 — `fa5d484`) — `COMPLETE`
- **Citizen-Only Endpoint Surface (`grievances.py`):** `POST /api/v1/grievances` (`201 Created` / `200 OK` replay + `X-Idempotent-Replay: true`), `GET /api/v1/grievances`, `GET /api/v1/grievances/{grievance_id}`.
- **Confirmation & Validation Guards:** `GrievanceCreateRequest` requires `confirm_submission: StrictBool` validated `is True` (`schemas/grievance.py:26,75-82`), backed by an explicit service-layer guard `if payload.confirm_submission is not True` (`grievance_service.py:143`) and DB `CHECK (citizen_confirmed IS TRUE)`.
- **Idempotency (`grievance_service.py:72-179,295-330`):**
  - Requires non-blank `Idempotency-Key` header (`<= 128` chars).
  - Computes canonical SHA-256 hash (`compute_grievance_request_hash`) over normalized fields.
  - Checks `(citizen_user_id, idempotency_key)` **before** querying `grievance_category_master` so retries remain immune to later catalog changes.
  - Compares digests via `hmac.compare_digest` (`L113`); mismatches return `409 Conflict` without leaking the existing grievance, and log `GRIEVANCE_IDEMPOTENCY_CONFLICT`.
  - Uniqueness races (`IntegrityError` on `uq_grievances_citizen_idempotency_key`) trigger `db.rollback()` and re-query `_find_by_citizen_idempotency_key` (`L295-L308`).
- **Policy Snapshot & Immutability (`0003_phase3_grievances.py`):** Snapshots all `CategoryPolicy` fields onto `grievances`, derives `initial_status` solely from `policy.requires_human_review`, sets `sla_due_at = created_at + timedelta(days=policy.sla_days)`, inserts the initial `GrievanceStatusHistory` row atomically, and installs PL/pgSQL & SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers protecting 26 immutable submission, ownership, policy, SLA, and idempotency columns while permitting 10 operational lifecycle columns.

#### C. Officer Assignments & Grievance Lifecycle (Inc 4 — `85ff249`) — `COMPLETE`
- **Tables Added (`0004_phase3_assignments_lifecycle.py`):**
  - `grievance_assignments`: At most one active row per grievance enforced by partial unique index `uq_grievance_assignments_one_active`. Triggers prevent deleting rows, editing 8 immutable provenance columns, or updating any row once `is_active IS FALSE`.
  - `grievance_status_history`: Strictly append-only (`BEFORE UPDATE`/`DELETE` triggers). Stores both `citizen_summary` and staff-only `internal_note`, plus verbatim `outcome_summary`, `outcome_actor`, and `outcome_at` on `RESOLVED` / `REJECTED` transitions (`ck_grievance_status_history_outcome_snapshot_matches_status`) so reopening a disputed grievance never destroys original evidence.
- **State Machine & Authorization (`lifecycle_service.py`):**
  - **Admin Assign/Reassign (`POST /api/v1/admin/grievances/{id}/assign`):** Verifies target is active `OFFICER`, matches operational `department_id`, and holds `can_handle_sensitive=True` if `policy_sensitive OR policy_identity_hiding`. Reassignment terminates the prior active row (`REASSIGNED`) and inserts a new active assignment.
  - **Officer Transitions (`POST /api/v1/officer/grievances/{id}/transition`):** Assigned, eligible officer may transition `ASSIGNED -> IN_PROGRESS`, `ASSIGNED -> RESOLVED`, or `IN_PROGRESS -> RESOLVED`.
  - **Citizen Confirm/Dispute (`POST /api/v1/grievances/{id}/confirm-resolution`, `/dispute`):** Owning citizen confirms `RESOLVED -> CLOSED` (setting `closed_at`) or disputes `RESOLVED` / `REJECTED -> DISPUTED`.
  - **Admin Adjudicate (`POST /api/v1/admin/grievances/{id}/adjudicate`):** `REOPEN` (`DISPUTED -> REOPENED`, ends active assignment with `DISPUTE_REOPENED`, increments `reopened_count`, clears current outcome fields while preserving history), `CLOSE` (`DISPUTED -> CLOSED`), or `REJECT` (non-closed/resolved active/disputed/reopened statuses `-> REJECTED`, keeping `closed_at = None` so citizen can dispute).
- **Officer Revocation Hook (`auth_service.py`):** Deactivating an officer, demoting (`OFFICER -> CITIZEN`), changing `department_id`, or revoking `can_handle_sensitive` atomically terminates affected active assignments (`OFFICER_DEACTIVATED`, `OFFICER_DEMOTED`, `OFFICER_DEPT_CHANGED`, `CLEARANCE_REVOKED`), returns active grievances (`ASSIGNED`/`IN_PROGRESS`) to `UNDER_HUMAN_REVIEW`, and appends `GrievanceStatusHistory` + `GRIEVANCE_ASSIGNMENT_REVOKED` audits inside the same transaction.
- **Concurrency & Stale-Token Protection (`lifecycle_service.py:85-122`):** Enforces canonical global lock order **`users` (`user_id ASC`) → `grievances` (`grievance_id ASC`) → `grievance_assignments` (`assignment_id ASC`)** via `SELECT ... FOR UPDATE`, and revalidates actor `is_active`, `role`, and `token_version` under user locks across all 5 lifecycle mutations and `admin_update_user`.
- **Identity-Hiding Masking (`schemas/lifecycle.py`):** List views omit `complaint_text`; when `policy_identity_hiding=True`, `citizen_user_id` and citizen history `actor_user_id` return `None` to **both** `OFFICER` and `ADMIN`. Citizen history omits `internal_note` and all staff `user_id` fields.

#### D. Audit Logging, Protected-Read Locking & DB Least Privilege (Inc 5 — `6f6e676`) — `COMPLETE`
- **Append-Only Schema (`0005_phase3_audit_logs.py`, `models/audit_log.py`):** `audit_logs` uses `JSON().with_variant(JSONB(), "postgresql")`, 9 `CHECK` constraints, 8 indexes, and `BEFORE UPDATE`/`DELETE` triggers blocking mutations.
- **Metadata Governance (`schemas/audit.py`):** Closed Pydantic v2 allowlists (`extra="forbid"`) for all 24 `AuditAction` enum entries + extensible registry `register_audit_event_schema()` (`AUDIT_EXTENSION_SCHEMAS`). Enforces depth `<= 3`, keys `<= 24`, string len `<= 256`, serialized size `<= 4096` bytes, fixed summary templates (`<= 500` chars), closed `APPROVED_AUDIT_ROUTE_NAMES` (`36` routes), `APPROVED_AUDIT_AGENT_NAMES`, and `approved_audit_model_names`.
- **Correlation IDs ([correlation.py](../../backend/app/core/correlation.py)):** Pure ASGI `CorrelationIdMiddleware` generates a fresh server UUIDv4 per HTTP request and discards any client `X-Request-ID` header to prevent log/CRLF injection or correlation spoofing.
- **Atomic Success vs. Isolated Failure Auditing (`audit_service.py`):** Success audits flush/commit inside the business transaction. Business failures (including `IntegrityError` in `submit_grievance`, lifecycle services, and `admin_update_user`) roll back dirty/read state and exit `sqlite_write_lock` before `_persist_isolated_failure_audit` writes a clean `FAILURE`/`DENIED` row. Missing-bearer and malformed/expired unverified JWTs are excluded from DB audit writes to prevent unauthenticated DB flooding (`deps.py:80-93`).
- **Protected-Read TOCTOU & Eager DTO Materialization (`lifecycle_service.py:262-623`):** On `policy_sensitive OR policy_identity_hiding` detail reads, acquires `users -> grievances -> assignments` locks, revalidates eligibility and `token_version`, eagerly builds frozen Pydantic response DTOs (`OfficerGrievanceDetailResponse` / `AdminGrievanceDetailResponse`) **before** commit (zero post-commit ORM reads even under `expire_on_commit=True`), and commits `PROTECTED_GRIEVANCE_ACCESSED` fail-closed (`503` with zero payload on audit failure).
- **Retention & Oracle Guard (`audit_service.py:55-115,415-420`, `admin_audit_logs.py`):** `retention_class` (`STANDARD` / `PROTECTED`) derives deterministically; `GET /api/v1/admin/audit-logs*` (`ADMIN`-only) masks `actor_user_id = None` when `is_identity_protected=True` and adds `is_identity_protected IS FALSE` whenever `?actor_user_id=` is supplied to block unmasking oracles.

#### Complete Verified API Endpoint Inventory (36 Endpoints Total)

| Router Prefix & Source File | Method & Path | Role / Access | Phase |
|---|---|---|---|
| Root ([main.py](../../backend/app/main.py#L75)) | `GET /health` | Public (no DB) | 1 |
| `/api/v1/auth` ([auth.py](../../backend/app/api/v1/auth.py)) | `POST /register`, `POST /login`, `GET /me`, `POST /change-password` | Public (`register`/`login`), Authenticated (`me`/`change-password`) | 3.1 |
| `/api/v1/admin/users` ([admin_users.py](../../backend/app/api/v1/admin_users.py)) | `POST ""`, `GET ""`, `PATCH /{user_id}` | `ADMIN` only | 3.1 |
| `/api/v1/categories` ([categories.py](../../backend/app/api/v1/categories.py)) | `GET ""`, `GET /{category_id}` | `CITIZEN`, `OFFICER`, `ADMIN` (role-projected) | 3.2 |
| `/api/v1/departments` ([departments.py](../../backend/app/api/v1/departments.py)) | `GET ""`, `GET /{department_id}` | `CITIZEN`, `OFFICER`, `ADMIN` (role-projected) | 3.2 |
| `/api/v1/grievances` ([grievances.py](../../backend/app/api/v1/grievances.py)) | `POST ""`, `GET ""`, `GET /{grievance_id}`, `GET /{grievance_id}/history`, `POST /{grievance_id}/confirm-resolution`, `POST /{grievance_id}/dispute` | `CITIZEN` owner only | 3.3 / 3.4 |
| `/api/v1/officer/grievances` ([officer_grievances.py](../../backend/app/api/v1/officer_grievances.py)) | `GET ""`, `GET /{grievance_id}`, `POST /{grievance_id}/transition` | `OFFICER` assigned + eligible only | 3.4 |
| `/api/v1/admin/grievances` ([admin_grievances.py](../../backend/app/api/v1/admin_grievances.py)) | `GET ""`, `GET /{grievance_id}`, `POST /{grievance_id}/assign`, `POST /{grievance_id}/adjudicate` | `ADMIN` only | 3.4 |
| `/api/v1/admin/audit-logs` ([admin_audit_logs.py](../../backend/app/api/v1/admin_audit_logs.py)) | `GET ""`, `GET /{audit_id}` | `ADMIN` only | 3.5 |
| `/api/v1/intake` ([intake.py](../../backend/app/api/v1/intake.py)) | `GET /languages`, `POST /drafts`, `POST /drafts/voice`, `GET /drafts`, `GET /drafts/{draft_id}`, `POST /drafts/{draft_id}/turns`, `POST /drafts/{draft_id}/voice`, `PATCH /drafts/{draft_id}`, `POST /drafts/{draft_id}/confirm` | `CITIZEN`/`OFFICER`/`ADMIN` (`/languages`); `CITIZEN` owner only (`/drafts*`) | 4.2 |
| **Total Registered HTTP Endpoints** | **36 routes** (`APPROVED_AUDIT_ROUTE_NAMES` verifies all 36 names) | Verified in [test_audit_logs.py](../../backend/tests/test_audit_logs.py#L391-L406) | 1–4.2 |

---

### 2.4 Phase 4 — Overall AI Architecture & Roadmap

Repository documentation ([ADR 0003](../../docs/architecture-decisions/0003-phase4-ai-core-and-contracts.md), [ADR 0004](../../docs/architecture-decisions/0004-phase4-multilingual-voice-intake.md), [evaluation-plan.md](../../docs/evaluation-plan.md), [security-and-privacy.md](../../docs/security-and-privacy.md)) and reserved registries ([audit_log.py](../../backend/app/models/audit_log.py#L53-L92), [audit.py](../../backend/app/schemas/audit.py#L376-L434)) map out a 12-part Phase 4 roadmap:

| Section | Planned Capability | Status | Concrete Evidence in Repository |
|---|---|---|---|
| **4.1** | AI Core, Contracts, Gateway, Redaction, Prompt Registry, Audit Bridge | `IMPLEMENTED, NOT FULLY VERIFIED` | `backend/app/ai/*.py`, `ADR 0003` (mocked tests pass; live Gemini untested) |
| **4.2** | Multilingual (10 langs) Text & Voice Intake + React Draft UI | `IMPLEMENTED, NOT FULLY VERIFIED` | `backend/app/ai/speech/`, `intake.py`, `intake_service.py`, `0006`, `frontend/src/` |
| **4.3** | Knowledge Base & Hybrid RAG (`pgvector` + precedents) | `PLANNED` | Reserved `RAG_AGENT`, `AI_RAG_RETRIEVED`, `evaluation-plan.md:20`; no `pgvector` code/deps |
| **4.4** | Policy Analysis Agent | `PLANNED` | Reserved `POLICY_AGENT`, `AI_POLICY_EVALUATED` |
| **4.5** | Intelligent Routing & Department Assignment Recommendation | `PLANNED` | Reserved `CLASSIFICATION_AGENT`, `AI_ASSIGNMENT_RECOMMENDED`, `ASSIGNMENT_ACTOR_TYPE=AI_SYSTEM` |
| **4.6** | Duplicate Detection & Incident Clustering | `PLANNED` | Reserved `DUPLICATE_AGENT`, `AI_DUPLICATE_LINKED`, `evaluation-plan.md:20` |
| **4.7** | Investigation Support | `PLANNED` | Listed in roadmap / `ADR 0003:8`; no agent code or dedicated audit enum yet |
| **4.8** | Resolution Recommendation | `PLANNED` | Listed in roadmap / `ADR 0003:8`; no agent code yet |
| **4.9** | Citizen Communication Generation | `PLANNED` | Listed in roadmap; `security-and-privacy.md:20,29` forbids exposing raw CoT/staff PII or sending real notifications |
| **4.10** | LangGraph Orchestration & Human-in-the-Loop (`ACTION_EXECUTOR_AGENT`) | `PLANNED` | Reserved `WORKFLOW_ORCHESTRATOR`, `ACTION_EXECUTOR_AGENT`, `AI_ACTION_BLOCKED`; `langgraph` not in `requirements.txt` |
| **4.11** | SLA Monitoring (`PREDICTIVE_AGENT`) | `PLANNED` | Reserved `PREDICTIVE_AGENT` in `AuditAgentName`; no SLA scheduler/cron implemented |
| **4.12** | End-to-End Evaluation & Integration (`evaluation-plan.md`) | `PARTIALLY IMPLEMENTED` | Mock/boundary harnesses exist for 4.1–4.2; live RAG/classification F1/Recall@K benchmarks not built yet |

#### Architectural Guardrails Enforcement Audit

| Guardrail | Implemented? | Exact Enforcement Evidence |
|---|---|---|
| 1. AI must not override deterministic category policy | **Yes (4.1–4.2)** | `intake_service.py:456-468,992` validates `candidate_category_id` against `grievance_category_master`; `submit_grievance()` reads `category_policy.py` and ignores AI urgency/notes. |
| 2. AI must not directly mutate grievance status or assignment | **Yes (1–4.2)** | Zero `AI_SYSTEM` write paths modify `grievances.status` or insert `grievance_assignments`; `grievances` CHECKs `ai_never_closes_or_rejects` and `rejected_never_ai_auto_closed`. |
| 3. Citizen confirmation required before submission | **Yes (3.3 & 4.2)** | Drafts reside in `intake_drafts`; submission requires `POST /api/v1/intake/drafts/{id}/confirm` with `confirm_submission: StrictBool = True` + `Idempotency-Key`, plus unchecked UI checkbox (`IntakeWorkspace.tsx:65,679`). |
| 4. Protected categories require human review | **Yes (2–4.2)** | `category_policy.py:42-45` + DB constraints `human_review_not_submitted`, `protected_requires_human_review`, `protected_never_ai_auto_closed`. |
| 5. AI workflows must not block core grievance submission | **Yes (3.3 & 4.2)** | `POST /api/v1/grievances` performs zero AI calls; `intake_service.py:368-445` runs redaction/LLM/Speech strictly outside DB locks (`db.rollback()` before inference). |
| 6. Synthetic precedents distinguished from official policy | **Yes (2) / Deferred (4.3)** | `mock_grievance_history.data_origin='SYNTHETIC_DEMO'`; `README.md` and `data/synthetic/README.md` warn explicitly; RAG retrieval itself is `PLANNED`. |
| 7. AI recommendations not presented as authoritative decisions | **Yes (4.2)** | `IntakeDraft.suggested_urgency` + `urgency_evidence` labeled "Advisory Urgency (non-binding)" in UI (`IntakeWorkspace.tsx:496,531`) and `intake.py:78`. |
| 8. Citizen views must not expose internal notes or staff PII | **Yes (3.2–4.2)** | `CitizenHistoryEntryResponse`, `CategoryCitizenResponse`, and `IntakeDraftResponse` strictly omit `internal_note`, staff `user_id`, `sensitive`, `identity_hiding`, `policy_note`, `auto_resolution_allowed`. |

---

### 2.5 Phase 4.1 — AI Core, Contracts & Foundation

Inspected all files under `backend/app/ai/` (`__init__.py`, `config.py`, `contracts.py`, `errors.py`, `gateway.py`, `prompt_registry.py`, `prompts/foundation.py`, `providers/gemini.py`, `providers/mock.py`, `redaction.py`, `telemetry.py`, `audit_bridge.py`). Status: `IMPLEMENTED, NOT FULLY VERIFIED` (code complete and unit-tested cleanly; live Gemini API untested).

- **Execution Flow:**
  ```
  Caller Input ─▶ Pydantic Contract (AIRequest, extra="forbid", frozen=True)
               ─▶ Policy-Aware PII Redaction (redact_grievance_text -> STANDARD | STRICT_PROTECTED)
               ─▶ PromptRegistry.render() (static system_instruction + delimited <untrusted_grievance_data>)
               ─▶ LLMGateway.execute_structured()
                   ├─ Fail-closed allowlist check (require_approved_model -> UnapprovedModelError if empty/unlisted)
                   ├─ Bounded retry loop (1 + max_retries) strictly on RETRYABLE_AI_ERROR_CODES
                   │   (TIMEOUT, RATE_LIMITED, PROVIDER_UNAVAILABLE) with capped exponential backoff
                   ├─ Provider adapter: GeminiLLMProvider (google-genai==3.9.0, HttpRetryOptions(attempts=1))
                   │   or MockLLMProvider
                   └─ Strict Pydantic output_schema validation (AIInvalidStructuredOutputError on mismatch)
               ─▶ AITelemetryTracker.record() (failure-isolated; sinks cannot crash gateway)
               ─▶ Audit Bridge (add_gateway_success_audit inside caller TX; or record_gateway_failure_audit after rollback)
  ```
- **Model Allowlisting & Secrets (`ai/config.py`, `ai/errors.py`):**
  - `AIConfig.gemini_api_key` uses `SecretStr`, rejects missing or placeholder `"replace-with-gemini-api-key"`.
  - Empty `ai_approved_models` fails closed (`UnapprovedModelError`, `0` provider calls).
  - `sanitize_error_message()` strips `AIza...`, `Bearer ...`, `api_key=...`, `key=...`, and control bytes before creating `NormalizedAIError` or raising `AIGatewayError`.
- **PII Redaction (`ai/redaction.py`):**
  - `STANDARD` masks secrets, emails, Indian mobile numbers, 12-digit Aadhaar-like numbers, PAN numbers, and labeled IDs (`voter_id`, `epic`, `passport`, `ration_card`, `bank_account`, `ifsc`, etc.) while keeping civic numbers (`Ward 14`, years, rupee amounts).
  - `STRICT_PROTECTED` (auto-enabled when `policy_sensitive` or `policy_identity_hiding`) adds UUIDs and explicit self-identification / home-address phrases in English, Hindi (Devanagari + Hinglish), and Marathi. Docstring (`L3-L10`) transparently notes regex boundaries for unstructured names.
- **Prompt Injection Defense (`ai/prompt_registry.py`):** Verifies at registration time that system instructions NEVER contain `{variable}` placeholders (`L59-L64`) and strips control bytes + spoofed `<untrusted_grievance_data>` / `</untrusted_grievance_data>` tags from user inputs (`L21-L33`).
- **Audit Failure Propagation (`ai/audit_bridge.py`, `services/intake_service.py`):**
  - `add_gateway_success_audit` attaches `AI_GATEWAY_EXECUTED` (`AiGatewayExecutedMetadata`) inside caller's transaction (`AI_SYSTEM`, enforcing `approved_audit_model_names`).
  - `record_gateway_failure_audit` defaults to `raise_on_audit_failure=True` (`L222`) so direct gateway audit failures fail loudly (verified in PG Test 13 `test_postgres_integration.py:3800-3816`), AND safely attributes pre-execution `UNAPPROVED_MODEL` blocks to `AuditActorType.SYSTEM` with `agent_name=None, model_name=None` (`L255-L258`) so untrusted model strings never enter `audit_logs`.
  - Note: In `intake_service.py:443` and `764`, HTTP handlers pass `raise_on_audit_failure=False` so an audit write fault does not mask the primary `422`/`429`/`503`/`504` HTTP response returned to the citizen.
- **Added Dependencies (`backend/requirements.txt`):** `google-genai==3.9.0` (which brings transitive `httpx2` imported directly in `gemini.py:9` and `speech/providers/gemini.py:7`) and `python-multipart==0.0.34`.

---

### 2.6 Phase 4.2 — Multilingual Voice & Text Conversational Intake

Inspected backend (`intake.py`, `intake_service.py`, `schemas/intake.py`, `models/intake_draft.py`, `ai/intake_contracts.py`, `ai/prompts/intake.py`, `ai/speech/*`, `0006_phase4_intake_drafts.py`) and frontend (`frontend/src/*`). Status: `IMPLEMENTED, NOT FULLY VERIFIED`.

#### Multilingual & Speech Capabilities Matrix
Text intake supports **10 target languages plus `mixed` and `uncertain`** in extraction contracts (`intake_contracts.py:9-22`), DB `CHECK` constraints (`0006`), prompts (`intake.multilingual_extract@v1`), and React language selectors. Voice recognition (`speech/contracts.py:49-113`) distinguishes documented Gemini audio support from unsupported dialects:

| Code | Language | Text Intake Support (Schema/Mock Tested) | Speech ASR Support (`GeminiSpeechProvider`) | Live Benchmark Quality | Documented Constraints / Honesty Behavior |
|---|---|---|---|---|---|
| `mr` | Marathi | Implemented (Devanagari tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Rural dialects may need clarification turn |
| `hi` | Hindi | Implemented (Hinglish & Devanagari tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Hinglish overlaps with related North Indian languages |
| `en` | English | Implemented (tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Indian accents require citizen review |
| `kn` | Kannada | Implemented (script tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |
| `te` | Telugu | Implemented (script tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |
| `bho` | Bhojpuri | Implemented (`bho` distinct from `hi` + PG Test 14) | **`UNSUPPORTED`** | `UNVERIFIED` (unsupported ASR) | **Truthfulness Guard:** `GeminiSpeechProvider` (`L194-L202`) & UI (`IntakeWorkspace.tsx:26,388`) surface `UNSUPPORTED` + warnings, map `hi`/Bhojpuri ASR ambiguity to `uncertain`, never mislabeling Hindi ASR as verified Bhojpuri |
| `gu` | Gujarati | Implemented (script tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |
| `bn` | Bengali | Implemented (script tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |
| `ta` | Tamil | Implemented (script tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |
| `fr` | French | Implemented (accents tested offline) | `DOCUMENTED` | `UNVERIFIED` locally | Live audio accuracy unmeasured locally |

- **Text Intake & Lock-Free 3-Phase Execution (`intake_service.py:303-653`):**
  1. **Short read snapshot** loads draft, prior turns, previously asked questions, and public Category Master descriptors (`category_id | category | subcategory`, omitting `sensitive`/`identity_hiding`/`policy_note`), then closes (`db.rollback()`).
  2. **Inference outside DB locks:** Applies `redact_grievance_text` (upgrading to `STRICT_PROTECTED` if current candidate category is protected), renders `intake.multilingual_extract@v1`, invokes `LLMGateway` returning `IntakeModelExtractionOutput`. Preserves raw input (`original_text`), deduplicates follow-up questions (`_deduplicate_followups`), nullifies hallucinated `candidate_category_id` values not in `grievance_category_master` (`L455-L461`), preserves `citizen_confirmed_language`, and never invents missing locations.
  3. **Short atomic write transaction:** Persists `IntakeDraft`, two `IntakeTurn` rows (`CITIZEN` + `ASSISTANT`), `AI_GATEWAY_EXECUTED` audit, and `AI_INTAKE_STRUCTURED` audit (`turn_count` bounded by `intake_max_turns = 20`).
- **Voice Intake & Audio Validation (`speech/audio_validation.py`, `speech/gateway.py`):**
  - Route reads at most `speech_max_audio_bytes + 1` bytes (`5 MB` default, `intake.py:86`).
  - Sniffs magic headers directly (`RIFF/WAVE`, `ID3`/MPEG sync, `OggS`, WebM EBML `\x1a\x45\xdf\xa3`, ISO BMFF `ftyp`, `fLaC`, ADTS AAC) and rejects mismatched `Content-Type` claims.
  - Parses WAV headers (`wave.open`) to confirm positive frames and duration `<= 120.0s`; compressed formats rely on optional client `duration_seconds` (`<= 120s`).
  - Writes briefly inside `tempfile.NamedTemporaryFile(prefix="grs_voice_", delete=False)` (`L162-L181`) with `finally: os.unlink(...)`; zero raw audio columns exist in `intake_turns` or `intake_drafts`.
- **Confirmation Gate Preventing Auto-Submission (`intake_service.py:910-1015`):**
  - Creating/updating drafts (`POST /drafts`, `/turns`, `/voice`, `PATCH /drafts/{id}`) NEVER writes to `grievances`.
  - `POST /api/v1/intake/drafts/{id}/confirm` checks `confirm_submission is True` (`StrictBool`), draft completeness (`category_id`, confirmed/detected language in `CONFIRMED_LANGUAGE_CODES`, `title >= 5`, `complaint_text >= 10`, `taluka >= 2`, `locality >= 2`), delegates exclusively to Phase 3 `submit_grievance()`, and links `submitted_grievance_id` (unique `1:1` constraint `uq_intake_drafts_submitted_grievance`).
- **Frontend Implementation (`frontend/src/`):**
  - `App.tsx` keeps JWT `access_token` strictly in React `useState` memory (zero `localStorage` usage).
  - `AuthPanel.tsx` implements real `/api/v1/auth/login` and `/api/v1/auth/register` forms with 8-char password validation and alert regions.
  - `IntakeWorkspace.tsx` renders language selector + ASR capability warning (`UNSUPPORTED` for `bho`), `MediaRecorder` microphone capture + `<input type="file" accept="audio/*">`, turn thread, editable draft form (`title`, `complaint_text`, `transcript_text`, `citizen_confirmed_language`, category, taluka/locality/district/state), advisory urgency banner, unchecked confirmation checkbox gating `Confirm & Submit Grievance`, and post-submit receipt (`Grievance ID`, `Status`, `Department`, `Human Review Required`, `Confirmed Language`).
  - Covered by 2 Vitest component tests ([IntakeWorkspace.test.tsx](../../frontend/src/components/IntakeWorkspace.test.tsx)) with stubbed `fetch`.
- **Migration `0006_phase4_intake_drafts.py`:** Expands `ck_grievances_valid_input_language` to 11 values (`10 langs + 'mixed'`) using `batch_alter_table(..., recreate="always")` on SQLite while dropping and faithfully recreating the exact `IMMUTABLE_GRIEVANCE_COLUMNS` triggers from `0003`, creates `intake_drafts` + `intake_turns` (JSON/JSONB, 13 CHECK constraints combined, FKs + `uq_intake_drafts_submitted_grievance`, `uq_intake_turns_draft_turn_index`), and cleanly reverses on `downgrade()`.

---

## 3. Database & Security Architecture Audit

### 3.1 Migration Revision History (`0001` → `0006`)

| Rev Order | Revision ID (Len <= 32) | `down_revision` | Tables Created / Altered | Key Constraints, Indexes & Triggers |
|---|---|---|---|---|
| 1 | `0001_phase2_dataset_tables` (27) | `None` | `department_directory`, `grievance_category_master`, `mock_grievance_history` | `sla_days > 0`, 3 `RESTRICT` FKs, 7 indexes |
| 2 | `0002_phase3_users_auth` (22) | `0001_phase2_dataset_tables` | `users` | `uq_users_email`, `valid_role`, `token_version >= 1`, `officer_dept_consistency`, `sensitive_officer_only`, 3 indexes |
| 3 | `0003_phase3_grievances` (22) | `0002_phase3_users_auth` | `grievances` | `uq_grievances_citizen_idempotency_key`, 19 CHECKs (policy/status/AI safety invariants), 8 indexes, `BEFORE UPDATE`/`DELETE` immutability triggers (26 immutable columns) |
| 4 | `0004_phase3_lifecycle` (21; shortened from 32+ overflow) | `0003_phase3_grievances` | `grievance_assignments`, `grievance_status_history` (+ initial history backfill) | Partial unique index `uq_grievance_assignments_one_active`, 4 assignment CHECKs, 7 history CHECKs (`outcome_snapshot_matches_status`), append-only triggers on history, immutable/terminated guards on assignments |
| 5 | `0005_phase3_audit_logs` (22) | `0004_phase3_lifecycle` | `audit_logs` | `JSON`/`JSONB`, 9 CHECKs (`audit_actor_user_consistency`, `identity_protected_requires_protected_retention`, `ai_metadata_only_for_ai_system`), 8 indexes, append-only `BEFORE UPDATE`/`DELETE` triggers |
| 6 | `0006_phase4_intake_drafts` (25) | `0005_phase3_audit_logs` | Alters `grievances`; creates `intake_drafts`, `intake_turns` | Expands `valid_input_language` to 11 codes (recreating SQLite triggers cleanly), `uq_intake_drafts_submitted_grievance`, `uq_intake_turns_draft_turn_index`, `confirmed_draft_requires_grievance_link`, 13 CHECKs; no append-only triggers on mutable drafts |

### 3.2 Complete Application Table Inventory (`11` Public Tables Including `alembic_version`)

1. `department_directory` (20 synthetic dept rows; read-only for runtime)
2. `grievance_category_master` (30 synthetic policy rows; read-only for runtime)
3. `mock_grievance_history` (800 synthetic historical rows; read-only for runtime)
4. `users` (citizens, officers, admins; column-restricted UPDATEs for runtime)
5. `grievances` (confirmed citizen grievances + immutable snapshot; column-restricted UPDATEs for runtime; immutable/no-delete triggers)
6. `grievance_assignments` (provenance + active tracking; column-restricted UPDATEs on termination columns only; triggers prevent editing ended rows or provenance)
7. `grievance_status_history` (append-only lifecycle audit & outcome snapshots; `SELECT, INSERT` only for runtime + triggers)
8. `audit_logs` (append-only governance/security/AI audit trail; `SELECT, INSERT` only for runtime + triggers)
9. `intake_drafts` (mutable citizen-owned AI drafts until `CONFIRMED_SUBMITTED`; `SELECT, INSERT, UPDATE` for runtime; zero `DELETE`)
10. `intake_turns` (conversational turn history; `SELECT, INSERT` only for runtime; zero `DELETE`/`UPDATE`)
11. `alembic_version` (Alembic state; owned by `grs_migrator`; inaccessible to `grs_app_runtime`)

### 3.3 PostgreSQL Isolation, Roles & Least-Privilege Model

- **Databases (`127.0.0.1:55432`, PostgreSQL 18.7 on Windows):**
  - `grievance_verify`: Non-test verification database used for read-only connectivity, migration, privilege inspection, and FastAPI runtime smoke testing. Explicitly rejected by `pg_test_guards.py:110-114` to protect against destructive `TRUNCATE` test fixtures.
  - `grievance_test`: Dedicated isolated integration-test database. Protected by fail-closed URL validation (`pg_test_guards.py`: `postgresql+psycopg` only, host `127.0.0.1` only, port `55432` only, db `grievance_test` only, no query/fragment strings), non-`postgres` distinct roles, `pytest-xdist` rejection (`L48-L58`), and session-level `pg_try_advisory_lock(5139543250656445780)` held on a dedicated `NullPool` connection.
- **Role Boundaries:**
  - `grs_migrator` (non-superuser): Owns `grievance_verify`/`grievance_test` `public` schema, executes Alembic migrations (`0001`–`0006`) and synthetic CSV ingestion, and runs `TRUNCATE` cleanup inside integration fixtures. Database triggers (`0003`, `0004`, `0005`) prevent accidental `UPDATE`/`DELETE` unless explicitly bypassed by table owner DDL.
  - `grs_app_runtime` (non-superuser, no role memberships): Granted `USAGE` (denied `CREATE`) on `public`, `SELECT` only on catalog tables (`department_directory`, `grievance_category_master`, `mock_grievance_history`), `SELECT, INSERT` only on `audit_logs`, `grievance_status_history`, and `intake_turns`, `SELECT, INSERT, UPDATE` on `intake_drafts` (0006 grants per `apply_phase42_pg_migration.py:143-146`), column-level `UPDATE` only on mutable columns of `users`, `grievances`, and `grievance_assignments`, zero `DELETE`/`TRUNCATE` anywhere, and zero access to `alembic_version`.
- **Verification of `0006` & Runtime Privileges Chronology:** After [apply_phase42_pg_migration.py](../../backend/apply_phase42_pg_migration.py#L139-L152) upgraded `grievance_test` to `0006_phase4_intake_drafts` and applied `intake_drafts`/`intake_turns` grants, an initial test run aborted at [test_postgres_integration.py](../../backend/tests/test_postgres_integration.py#L285) due to a `grs_app_runtime` password mismatch (even while `grs_migrator` preflight passed `0006`, 11 tables, and `20/30/800` catalog rows). Following runtime credential correction by the operator, the subsequent execution passed all 14 PostgreSQL integration tests (`14 passed in 17.23s`, `Exit code: 0`), including Test 13 (Phase 4.1 AI audit bridge) and Test 14 (Phase 4.2 intake drafts, JSONB, `'bho'` constraint, and `intake_*` runtime grants).

---

## 4. Testing & Verification Audit Matrix

> **Audit Transparency Note:** Following audit rule *"Do not execute application code or database operations merely to collect evidence"*, no tests or migrations were re-executed during this audit. Below separates **Repository-Verified Static Test Inventory & Directly Observed Evidence** from **Historical Unverified Session Claims** (metrics reported prior to this audit whose raw runner logs are not committed inside the repo).

### 4.1 Static Inventory & Verification Status Table

| Area / Suite | Source File | Functions (`def test_`) | Collected Items (w/ `@parametrize`) | Directly Observed Evidence | Historical Reported Result (Status) |
|---|---|---|---|---|---|
| Phase 1 Health | [test_health.py](../../backend/tests/test_health.py) | 1 | 1 | Test file verified; zero-DB `/health` check | Part of SQLite suite (`COMPLETE`) |
| Phase 2 Models & Migrations | [test_db_models_and_migrations.py](../../backend/tests/test_db_models_and_migrations.py) | 5 | 5 | Offline PG DDL compile + SQLite roundtrip | Part of SQLite suite (`COMPLETE`) |
| Phase 2 Datasets & Ingestion | [test_datasets_and_ingestion.py](../../backend/tests/test_datasets_and_ingestion.py) | 10 | Verified parametrized validation + CLI | Validates CSV BOMs, FKs, duplicates, rollback | Part of SQLite suite (`COMPLETE`) |
| Phase 3 Auth & Users | [test_auth_and_users.py](../../backend/tests/test_auth_and_users.py) | 19 | Includes Argon2 concurrency, JWT, lockout, last-admin | Committed at `d79deba` & `6f6e676` | Part of SQLite suite (`COMPLETE`) |
| Phase 3 Catalog APIs | [test_categories_and_departments.py](../../backend/tests/test_categories_and_departments.py) | 8 | Role-projected views, 403 filter blocks | Committed at `36a901a` | Part of SQLite suite (`COMPLETE`) |
| Phase 3 Grievances | [test_grievances.py](../../backend/tests/test_grievances.py) | 7 | Confirmation, idempotency hash, triggers | Committed at `fa5d484` & `85ff249` | Part of SQLite suite (`COMPLETE`) |
| Phase 3 Lifecycle & Assign | [test_assignments_and_lifecycle.py](../../backend/tests/test_assignments_and_lifecycle.py) | 12 | Lock order, outcome preservation, revocation | Committed at `85ff249` & `6f6e676` | Part of SQLite suite (`COMPLETE`) |
| Phase 3 Audit Logs | [test_audit_logs.py](../../backend/tests/test_audit_logs.py) | 10 | Metadata allowlist, 36 routes check, TOCTOU | Uncommitted update covers `0006` + `intake` router | Part of SQLite suite (`COMPLETE`) |
| PG Safety Guards | [test_postgres_safety_guards.py](../../backend/tests/test_postgres_safety_guards.py) | 10 | **29** (8 `bad_db` + 12 `bad_url` + 9 tests) | Verified exact `@parametrize` items in source | Reported `29 passed` (`COMPLETE` on Phase 3 commit) |
| **Phase 4.1 AI Foundation** | [test_ai_foundation.py](../../backend/tests/test_ai_foundation.py) | 12 | **23+** (includes 6 + parametrized SDK error cases) | Mocked `google-genai` SDK + `MockLLMProvider`; zero live API | Reported `32 passed` focused, `137 passed, 13 skipped` full (`UNVERIFIED` raw log; live Gemini `UNVERIFIED`) |
| **Phase 4.2 Multilingual Intake** | [test_phase4_intake.py](../../backend/tests/test_phase4_intake.py) | 7 | **16** (10 `MULTILINGUAL_CASES` + 6 E2E/atomic tests) | Mock LLM/Speech + mocked `google-genai` speech + SQLite atomic confirm race; zero live API | Reported inside full offline suite **`153 passed, 15 skipped, 0 failed, 0 errors`** (`168` collected; live ASR/LLM `NOT VERIFIED`) |
| **Live PostgreSQL Integration** | [test_postgres_integration.py](../../backend/tests/test_postgres_integration.py) | **15** | **15** (`pg_env` + `pg_clean_db`) | Tests 1–15 inspected; earlier run failed at `L285` (`grs_app_runtime` password auth), followed by `14/14` pass, and later user-executed **`15 passed, 0 failed, 0 skipped` (`13.80s`, `Exit code: 0`)** including Test 15 | User-executed live PG run (`15/15`, `Exit code: 0`) verified Phases 3–4.2 + Finding A; not a stress/load test |
| **Frontend Component Tests** | [IntakeWorkspace.test.tsx](../../frontend/src/components/IntakeWorkspace.test.tsx) | 7 `it()` blocks | 7 | Stubbed `fetch`; tests Bhojpuri `UNSUPPORTED`, MR intake, voice WAV edit, Finding B (dirty auto-PATCH, failure preservation, unchanged skip, `useRef` double-click guard), and Finding C (`CategoryOption`) | Previously reported **`7 passed`**, `oxlint` `0 warnings/errors`, `tsc -b && vite build` passed (browser E2E `NOT VERIFIED`) |

### 4.2 Enumeration of the 15 Opt-In PostgreSQL Integration Tests (`backend/tests/test_postgres_integration.py`)

1. `test_pg_preflight_identity_lock_schema_and_catalog` — Dual-role identity, advisory lock, 11 `public` tables, Alembic `0006_phase4_intake_drafts`, `20/30/800` catalog rows.
2. `test_pg_jsonb_roundtrip_containment_and_audit_check_constraints` — Real PG `JSONB` containment + 9 `audit_logs` `CHECK` constraints.
3. `test_pg_append_only_update_delete_and_truncate_protections` — `42501` privilege denials (`grs_app_runtime`) and `P0001` PL/pgSQL trigger denials (`grs_migrator`), plus valid mutable `grievances` updates.
4. `test_pg_runtime_least_privilege_boundaries_and_for_update_returning` — Denied `CREATE`/`alembic_version`/catalog writes/immutable updates/`DELETE`; allowed column `UPDATE`, `SELECT ... FOR UPDATE`, `UPDATE ... RETURNING`.
5. `test_pg_transaction_rollback_atomicity_and_failure_audit` — PG `23514` failure, rollback, clean failure audit write without `25P02`.
6. `test_pg_concurrent_assignment_reassignment_and_officer_revocation` — Two-connection `pg_locks` contention on assignment vs. `admin_update_user` revocation.
7. `test_pg_concurrent_grievance_lifecycle_transitions` — Two-connection serialized transition race checks.
8. `test_pg_concurrent_idempotency_unique_index_race` — Two-connection PG `23505` duplicate-key race recovery.
9. `test_pg_protected_read_toctou_and_access_revocation_races` — Two-connection protected-read lock contention vs. clearance revocation (`401`) and reassignment (`404`).
10. `test_pg_fastapi_end_to_end_runtime_workflow` — `TestClient(app)` HTTP workflow under `grs_app_runtime`.
11. `test_pg_admin_update_user_integrity_error_rollback_and_failure_audit` — `23514` `IntegrityError` rollback + `ADMIN_USER_UPDATED` `FAILURE` (`db_error`) audit.
12. `test_pg_lifecycle_mutation_stale_token_race_rejected` — Stale `token_version` (`401`) behind concurrent password rotation.
13. `test_pg_phase4_ai_audit_bridge_integration` — Phase 4.1 `AI_GATEWAY_EXECUTED` JSONB persistence, `PROTECTED` retention, zero-PII/secret check, `SYSTEM` unapproved-model block, rollback & fail-loud audit error, `grs_app_runtime` `audit_logs` least privilege.
14. `test_pg_phase42_intake_drafts_multilingual_and_confirmation_transaction` — Phase 4.2 `bho` draft creation (`intake_drafts`/`intake_turns`), JSONB containment query, `PATCH`, explicit confirm into `grievances` (`'bho'`), and `intake_*` runtime privilege enforcement.
15. `test_pg_phase42_concurrent_intake_confirmation_atomic` — Two-connection PostgreSQL `SELECT ... FOR UPDATE` serialization verifying distinct-key concurrency (`1` created + `1` `409`), identical-key concurrent replay, and simulated linkage fault rollback + recovery (**Finding A**).

---

## 5. Development Journey & Problem-Solving History

Every major engineering issue below is reconstructed from Git commits (`d09ac40`–`6f6e676`), Alembic scripts, `docs/security-and-privacy.md`, ADRs, and directly observed run outputs.

| Problem | Category | Root Cause | Investigation | Fix | Verification | Remaining Risk |
|---|---|---|---|---|---|---|
| **1. CSV UTF-8 BOM & undocumented schema columns** (`ADR 0002`) | Environment / Data Format | Hackathon CSVs contained `\ufeff` BOMs and extra columns (`is_real_contact`, `notes`, `policy_note`, `data_origin`) absent from summary guides. | Inspected CSVs prior to schema finalization (`ADR 0002:12-16`). | Opened CSVs with `utf-8-sig` and modeled all 10/12/20 columns faithfully in `0001` & `validator.py`. | `test_datasets_and_ingestion.py` + PG catalog checks (`20/30/800`). | Low; custom CSV variants require matching columns. |
| **2. Protected-read TOCTOU & `expire_on_commit=True` leak** (Phase 3.5) | Application Bug (Concurrency / ORM) | Returning ORM objects after committing protected-read audit triggers lazy SQL queries outside authorization locks if `expire_on_commit=True`; unlocked reads risk stale clearance. | Traced officer/admin detail read paths against concurrent officer revocation. | Enforced `users -> grievances -> assignments` locks, revalidated `token_version` + eligibility, built frozen DTOs **before** `db.commit()`, and recorded `PROTECTED_GRIEVANCE_ACCESSED` fail-closed (`lifecycle_service.py:262-623`). | `test_audit_logs.py:1138` + PG Test 9. | Low; unprotected reads remain lock-free (safe because policy flags are immutable). |
| **3. Stale `token_version` race in mutations & `admin_update_user` audit gap** (Phase 3.5, `6f6e676`) | Application Bug (Security / Auditing) | Concurrently rotated password/revoked token could still pass `get_current_user` prior to row locks; `admin_update_user` `IntegrityError` did not persist failure audit post-rollback. | Security review of `auth_service.py` and all 5 lifecycle functions (`security-and-privacy.md:51,59`). | Captured `expected_tv` before `_discard_clean_read_tx()`/`_lock_users()` and rejected mismatch with `401` under lock; added `db_error` metadata + post-rollback `ADMIN_USER_UPDATED` failure audit (`auth_service.py`). | `test_audit_logs.py:2025,2166` + PG Tests 11–12. | Low; requires single-row lock contention on `users`. |
| **4. SQLite lock vs. PG `25P02` aborted transaction contamination** (Phase 3.5) | Cross-Dialect Architecture Bug | Writing failure audit inside non-reentrant `sqlite_write_lock` or aborted PostgreSQL session raised deadlock or `InFailedSqlTransaction` (`25P02`). | Traced SQLAlchemy session states on rollback (`audit_service.py:254`). | Exited `sqlite_write_ctx` and forced `db.rollback()` before `_persist_isolated_failure_audit`; PG tests isolate expected failures in savepoints/fresh sessions. | `test_audit_logs.py:1886` + PG Test 5. | Low; relies on callers always calling `record_business_failure_audit` outside `sqlite_write_ctx`. |
| **5. Migration `0004` `:initial` bind parameter & 32-char `version_num` overflow** | Application / Migration Bug | PostgreSQL backfill MD5 SQL contained `':initial'` (parsed by SQLAlchemy `text` as bind param `'initial'`) and `0004_phase3_assignments_lifecycle` (34 chars) exceeded Alembic `alembic_version.version_num` `VARCHAR(32)`. | Live Windows PG `grs_migrator` upgrade failed at `0004` (PG rolled back DDL cleanly). | Replaced `':initial'` with `':' \|\| 'initial'` (`0004:225-229`) and shortened revision ID to `0004_phase3_lifecycle` (`21` chars, `0004:14`, `0005:16`). | `test_assignments_and_lifecycle.py:230` + PG migration verified at `0005` and `0006`. | Resolved; future revisions must stay `<= 32` chars. |
| **6. Least-privilege PG `SELECT ... FOR UPDATE` with column grants** | Database Security / Config | Granting broad `UPDATE` on `users`/`grievances`/`grievance_assignments` exposed immutable/password columns; runtime needed `FOR UPDATE` without broad `UPDATE`. | Column-by-column audit across services (`security-and-privacy.md:65`). | Applied column-level `UPDATE` privileges for modified columns only; `SELECT, INSERT` only on append-only tables; verified `FOR UPDATE` & `UPDATE RETURNING` work (`Test 4`). | PG privilege audit + PG Test 4. | New columns in future phases must explicitly update runtime `GRANT` scripts (`apply_phase42_pg_migration.py`). |
| **7. Opt-in PG test harness safety & exception masking** (Phase 3.5) | Test Infrastructure Issue | Destructive `TRUNCATE` could target `grievance_verify` if misconfigured; cleanup errors during failed tests masked root assertion failures. | Designed fail-closed guard module (`pg_test_guards.py`). | Restricted URLs to `127.0.0.1:55432/grievance_test`, banned `postgres` superuser & `xdist`, held dedicated `NullPool` session advisory lock, implemented `run_failure_safe_cleanup()`. | 29 tests in `test_postgres_safety_guards.py`. | Low; still depends on interactive `run_pg_tests_1_4.py`. |
| **8. Missing Migration `0006` on `grievance_test` during Phase 4.2** | Environment / Provisioning Issue | PG integration preflight failed expecting 11 tables while `grievance_test` was still at revision `0005` (9 tables). | Inspected `_EXPECTED_PUBLIC_TABLES` vs live PG tables. | Created `backend/apply_phase42_pg_migration.py` verifying target identity, running `alembic upgrade head`, and applying `intake_drafts`/`intake_turns` grants. | Latest PG preflight passed `lock_conn` checks (`0006`, 11 tables, `20/30/800`). | Temporary `apply_phase42_pg_migration.py` remains in `backend/`. |
| **9. `grs_app_runtime` password auth failure & pytest traceback secret exposure** | Environment / Test Runner Security Issue | Earlier run of `run_pg_tests_1_4.py` failed at `test_postgres_integration.py:285` with `FATAL: password authentication failed for user "grs_app_runtime"`; pytest default `--tb=long` printed `psycopg` `conninfo`/`kwargs` exposing entered runtime password. | Inspected traceback and `run_pg_tests_1_4.py:32-43` (confirmed URL encoding worked properly; server rejected entered role password). | Operator corrected/aligned runtime credentials; subsequent execution passed all 14 tests (`14 passed in 17.23s`, `Exit code: 0`). Advised passing `--tb=short` (`run_pg_tests_1_4.py` still does not force `--tb=short` by default). | Auth failure resolved (`14 passed in 17.23s`, `Exit code: 0`). | **Medium:** `run_pg_tests_1_4.py:43` still omits default `--tb=short`, risking DSN exposure if a future connection error occurs. |

---

## 6. Git & Working-Tree Audit

- **Active Branch:** `main`
- **Current `HEAD`:** `6f6e67640fa1ee0a83b291034810678039e614ae`
- **Commit History (7 Commits Total):**
  1. `cb13cad` (`2026-12-11 12:24`) — `chore: initialize Phase 1 foundation` (31 files)
  2. `d09ac40` (`2026-12-11 14:30`) — `feat: add grievance database and dataset foundation` (28 files)
  3. `d79deba` (`2026-12-11 17:13`) — `feat: add Phase 3 authentication and user management` (23 files)
  4. `36a901a` (`2026-12-11 17:26`) — `feat: add Phase 3 categories and departments read APIs` (8 files)
  5. `fa5d484` (`2026-12-11 17:53`) — `feat: add Phase 3 grievance submission and idempotency` (9 files)
  6. `85ff249` (`2026-12-11 18:37`) — `feat: add Phase 3 officer assignments and grievance lifecycle` (15 files)
  7. `6f6e676` (`2026-12-12 16:44`) — `feat: complete Phase 3 security, lifecycle, and audit logging` (28 files)
- **Uncommitted Working-Tree Changes (Phase 4.1 + Phase 4.2 + Findings A–C):**
  - **21 Modified Tracked Files:** `.env.example`, `backend/app/config.py`, `backend/app/main.py`, `backend/app/models/__init__.py`, `backend/app/models/grievance.py`, `backend/app/schemas/audit.py`, `backend/app/services/audit_service.py`, `backend/app/services/grievance_service.py`, `backend/requirements.txt`, `backend/tests/test_audit_logs.py`, `backend/tests/test_postgres_integration.py`, `docs/evaluation-plan.md`, `docs/security-and-privacy.md`, `frontend/index.html`, `frontend/package-lock.json`, `frontend/package.json`, `frontend/src/App.css`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/tsconfig.app.json`, `frontend/vite.config.ts`.
  - **42 Untracked Files (plus `README.md` if modified afterwards):**
    - *Phase 4.1 Core:* `backend/app/ai/{__init__,config,contracts,errors,gateway,prompt_registry,redaction,telemetry,audit_bridge}.py`, `prompts/foundation.py`, `providers/{gemini,mock}.py`, `backend/tests/test_ai_foundation.py`, `docs/architecture-decisions/0003-phase4-ai-core-and-contracts.md`.
    - *Phase 4.2 Intake Backend:* `backend/alembic/versions/0006_phase4_intake_drafts.py`, `backend/app/ai/intake_contracts.py`, `prompts/intake.py`, `backend/app/ai/speech/*`, `backend/app/api/v1/intake.py`, `backend/app/models/intake_draft.py`, `backend/app/schemas/intake.py`, `backend/app/services/intake_service.py`, `backend/tests/test_phase4_intake.py`, `docs/architecture-decisions/0004-phase4-multilingual-voice-intake.md`.
    - *Phase 4.2 Frontend + Findings B & C:* `frontend/vitest.config.ts`, `frontend/src/api/intakeClient.ts`, `frontend/src/types/intake.ts`, `frontend/src/test/setup.ts`, `frontend/src/components/{AuthPanel.tsx,IntakeWorkspace.tsx,IntakeWorkspace.test.tsx}`.
    - *Temporary Scripts (do not commit):* `backend/run_pg_tests_1_4.py`, `backend/apply_phase42_pg_migration.py`.
    - *Audit Document:* `docs/audits/PROJECT_JOURNEY_AUDIT_PHASE_1_TO_4_2.md`.
- **Deleted Tracked Files:** `0`.

---

## 7. End-to-End Architecture & Lifecycle Walkthrough

### 7.1 Implemented Architecture & Control Boundaries (Phases 1–4.2)

```mermaid
flowchart TD
    Citizen["Citizen Browser / Mic"] --> ReactUI["React + TS UI (In-Memory JWT, Review & Checkbox Gate)"]
    ReactUI -->|"HTTP + CorrelationIdMiddleware"| FastAPI["FastAPI App + Rate Limiter + RBAC Deps"]

    subgraph "Advisory AI Layer (Lock-Free Outside DB TX)"
        FastAPI -->|"Upload <= 5MB"| AudioVal["Audio Magic-Byte & WAV Duration Validator"]
        AudioVal --> SpeechGW["SpeechGateway (Mock / Gemini + Bhojpuri Guard)"]
        FastAPI -->|"Text / Transcript"| Redact["PII Redaction (STANDARD / STRICT_PROTECTED)"]
        SpeechGW --> Redact
        Redact --> PromptReg["PromptRegistry (System vs untrusted_grievance_data)"]
        PromptReg --> LLMGW["LLMGateway (Fail-Closed Allowlist + Backoff Retries)"]
        LLMGW --> Provider["GeminiLLMProvider / MockLLMProvider"]
        Provider --> DraftParse["IntakeModelExtractionOutput + Category Allowlist Filter"]
    end

    DraftParse -->|"Short Atomic TX"| DraftDB[("PostgreSQL: intake_drafts & intake_turns")]
    ReactUI -->|"Citizen Inspect & Edit (PATCH)"| FastAPI
    FastAPI -->|"Draft Update"| DraftDB

    ReactUI -->|"Explicit Confirm Checkbox + confirm_submission=true + Idempotency-Key"| ConfirmAPI["POST /api/v1/intake/drafts/{id}/confirm"]

    subgraph "Deterministic Governance Layer (Phase 3 Core)"
        ConfirmAPI -->|"Delegates Strictly"| SubmitSvc["submit_grievance() (Idempotency + SHA-256)"]
        SubmitSvc --> Policy["category_policy.py (Authoritative SLA, Sensitive, Identity-Hiding)"]
        Policy -->|"Atomic TX + Immutability Triggers"| GrievanceDB[("PostgreSQL: grievances & grievance_status_history")]
        SubmitSvc --> AuditSvc["audit_service.py (Append-Only AuditLog)"]
        DraftParse -->|"AI Audit Bridge (AI_SYSTEM)"| AuditSvc
        AuditSvc --> AuditDB[("PostgreSQL: audit_logs JSONB + Triggers")]
    end
```

### 7.2 Realistic End-to-End Walkthrough: Marathi Rural Water Supply Complaint

Suppose a Marathi-speaking citizen in Shirpur village, Taluka Degloor reports: *"आमच्या गावात दोन महिन्यांपासून पाणी येत नाही."*

1. **Authentication & Language Inspection:** Citizen signs in via `AuthPanel.tsx` (`POST /api/v1/auth/login`), receiving an HS256 JWT stored only in React memory. `IntakeWorkspace` loads `GET /api/v1/intake/languages` and `GET /api/v1/categories` (Marathi `mr` shows `speech_recognition_status: DOCUMENTED`).
2. **Initial Complaint Submission to Intake (`POST /api/v1/intake/drafts`):** Citizen enters the Marathi sentence and optionally selects `mr`.
3. **Lock-Free AI Processing (`intake_service.py:324-449`):**
   - Backend reads `grievance_category_master` descriptors (`C004 | Water Supply | Irregular water supply`, omitting `sensitive`/`identity_hiding` flags) and closes the DB read snapshot (`db.rollback()`).
   - `redact_grievance_text()` masks any personal identifiers/secrets; `PromptRegistry` wraps the Marathi text inside `<untrusted_grievance_data type="citizen_input">`.
   - `LLMGateway` checks `AI_APPROVED_MODELS` and calls Gemini (currently live) or Mock (offline tests) expecting `IntakeModelExtractionOutput`.
4. **Structured Draft & Missing-Detail Detection (`intake_service.py:451-653`):**
   - Model detects `detected_language = "mr"`, proposes `candidate_category_id = "C004"` (verified against `grievance_category_master`), sets advisory `suggested_urgency = "MEDIUM"`, preserves `original_text`, leaves `broad_location_taluka` and `broad_location_locality` `null` (rule: never invent locations), populates `missing_details`, and asks a Marathi follow-up question (*"कृपया तुमचा तालुका आणि गावाचे नाव सांगा."*).
   - Backend persists `IntakeDraft` (`status = ACTIVE`), 2 `IntakeTurn` rows, `AI_GATEWAY_EXECUTED`, and `AI_INTAKE_STRUCTURED` in `audit_logs`. **Zero rows are written to `grievances`.**
5. **Follow-Up Turn & Citizen Edit (`POST /turns`, `PATCH /drafts/{id}`):** Citizen replies `"Degloor Shirpur"` in Turn 3. Extraction updates `broad_location_taluka="Degloor"`, `broad_location_locality="Shirpur"`, `status="READY_FOR_REVIEW"`, and omits already-asked questions. Citizen optionally edits locality to `"Shirpur Ward 2"` via `PATCH` (must click *"Save Draft Changes"* before confirming — see Risk #5).
6. **Explicit Citizen Confirmation (`POST /api/v1/intake/drafts/{id}/confirm`):** Citizen inspects the form, checks the explicit confirmation checkbox, and clicks *"Confirm & Submit Grievance"*. Backend requires `confirm_submission: true` (`StrictBool`) and `Idempotency-Key`.
7. **Deterministic Policy & Persistence (`submit_grievance()`):**
   - `grievance_service.py` checks idempotency hash, reads authoritative policy for `C004` (`Water Supply`, `D002`, `sla_days=5`, `sensitive=False`, `identity_hiding=False`, `requires_human_review=False`), sets `status = SUBMITTED` (`UNDER_HUMAN_REVIEW` if protected), calculates `sla_due_at`, and inserts `grievances` + initial `grievance_status_history` + `GRIEVANCE_SUBMITTED` audit atomically, then links `intake_drafts.submitted_grievance_id`.
   - **Beyond Phase 4.2 (`PLANNED`):** Later phases will trigger RAG retrieval over `mock_grievance_history` (`4.3`), AI routing suggestions (`4.5`), duplicate linking (`4.6`), and LangGraph SLA escalation (`4.10–4.11`), while existing Phase 3 Admin/Officer endpoints already handle assignment, investigation status transitions, citizen confirmation/dispute, and adjudication.

---

## 8. Known Limitations, Technical Debt & Concrete Risks

### High Severity

1. **`[RESOLVED — Uncommitted]` Two-Transaction Confirmation Race in `confirm_and_submit_intake_draft`** ([intake_service.py](../../backend/app/services/intake_service.py#L986-L1141), [grievance_service.py](../../backend/app/services/grievance_service.py#L221-L350))
   - *Historical Issue:* Previously `submit_grievance()` committed TX 1 before locking `intake_drafts` in TX 2.
   - *Resolution (Uncommitted):* Consolidated under one `sqlite_write_ctx` + `SELECT ... FOR UPDATE` lock via `stage_grievance_submission_in_tx()` and `_link_confirmed_draft()`, verified by SQLite concurrency tests and user-executed PG Test 15 (`15/15` passed).
2. **Pytest Default Verbose Traceback Can Expose PostgreSQL DSN Credentials on Error** ([run_pg_tests_1_4.py](../../backend/run_pg_tests_1_4.py#L43)) *(Open Runner Risk)*
   - *Evidence:* `run_pg_tests_1_4.py:43` still invokes pytest without `--tb=short` by default unless passed on CLI.
3. **Zero Live Gemini API / Real Audio / Browser E2E / Production Deployment Verification** ([test_ai_foundation.py](../../backend/tests/test_ai_foundation.py#L350), [test_phase4_intake.py](../../backend/tests/test_phase4_intake.py#L507), [evaluation-plan.md](../../docs/evaluation-plan.md)) — **NOT VERIFIED.**
4. **Phase 4.3 `pgvector` Unavailability Blocker** — Python `pgvector` is absent from `backend/.venv` and `backend/requirements.txt`; PostgreSQL 18.7 server extension files (`vector.control`/DLL) were not found in `C:\Program Files\PostgreSQL\18\share\extension` or `lib`, live `pg_available_extensions` SQL was not run, and `grs_migrator` is non-superuser.

### Medium Severity

5. **`[RESOLVED — Uncommitted]` Frontend Type Contract Mismatch (`responsible_department` & `default_priority`)** ([intake.ts](../../frontend/src/types/intake.ts#L42-L51)) — Aligned with `CategoryCitizenResponse` and covered by Vitest regression test (`responsible_department_name` removed).
6. **`[RESOLVED — Uncommitted]` Frontend Confirmation Dirty-Edits, Sync & Double-Click Race** ([IntakeWorkspace.tsx](../../frontend/src/components/IntakeWorkspace.tsx#L119-L184,L308-L375)) — Added 9-field dirty detection, save-before-confirm with failure preservation, `syncDraftToForm(confirmed.draft)` sync, and synchronous `submitInFlightRef` guard; covered by Vitest (`7/7`).
6. **Frontend Covers Only Auth & New Intake Drafts** ([App.tsx](../../frontend/src/App.tsx), [IntakeWorkspace.tsx](../../frontend/src/components/IntakeWorkspace.tsx))
   - *Evidence:* No UI screens exist for listing/resuming saved drafts (`GET /api/v1/intake/drafts`), abandoning drafts, citizen grievance tracking (`GET /api/v1/grievances`), citizen resolution confirmation/dispute, or Officer/Admin portals. Reloading the browser discards the in-memory JWT (`App.tsx:8`).
7. **Compressed Audio Formats Lack Server-Side Duration Verification** ([audio_validation.py](../../backend/app/ai/speech/audio_validation.py#L136-L152))
   - *Evidence:* Only `audio/wav` parses actual frame rate/count (`_extract_wav_duration_seconds`). For `MP3`, `OGG`, `WebM`, `MP4/M4A`, `FLAC`, and `AAC`, duration relies exclusively on an optional client-supplied `duration_seconds` form parameter (`intake.py:79`) bounded only by upload byte size (`5 MB`).
8. **Single-Process Rate Limiter & SQLite Write Lock** ([rate_limit.py](../../backend/app/core/rate_limit.py#L3-L6), [session.py](../../backend/app/db/session.py#L13))
   - *Evidence:* `SlidingWindowRateLimiter` uses an in-process `OrderedDict` and `threading.Lock()`. Running Uvicorn/Gunicorn with `--workers > 1` fragments rate-limit quotas across workers and breaks `sqlite_write_lock`.
9. **Split Model Allowlists (`AI_APPROVED_MODELS` vs `APPROVED_AUDIT_MODEL_NAMES`)** ([config.py](../../backend/app/config.py#L40-L46))
   - *Evidence:* `approved_audit_model_names` defaults to `[]` independently of `ai_approved_models`. While intentional (`ADR 0003:27`), adding a model to `AI_APPROVED_MODELS` without also adding it to `APPROVED_AUDIT_MODEL_NAMES` triggers a `500` inside `validate_approved_model_name` *after* the LLM call already executed.
10. **No Database Triggers Protecting `CONFIRMED_SUBMITTED` Drafts** ([0006_phase4_intake_drafts.py](../../backend/alembic/versions/0006_phase4_intake_drafts.py#L107-L205))
    - *Evidence:* Unlike `grievances` (triggers blocking immutable edits) and `audit_logs` / `grievance_status_history` (append-only triggers), `intake_drafts` relies solely on service-layer `409` checks (`intake_service.py:335,846`) to block post-submission edits.
11. **Deterministic Regex PII Redaction Boundaries & Audio Privacy Surface** ([redaction.py](../../backend/app/ai/redaction.py#L3-L10))
    - *Evidence:* Pattern matching covers EN/HI/MR self-identification cues and structured IDs, but lacks ML/NER coverage for the remaining 7 intake languages (`kn`, `te`, `bho`, `gu`, `bn`, `ta`, `fr`) or unframed personal names, and raw user voice bytes are transmitted externally to Gemini when `SPEECH_PROVIDER=gemini`.

### Low & Informational Findings

12. **Ephemeral Per-Request Telemetry & Unimplemented Observability Stack** ([intake_service.py](../../backend/app/services/intake_service.py#L83-L90), [telemetry.py](../../backend/app/ai/telemetry.py)) — `get_llm_gateway()` creates a new `AITelemetryTracker` per request, so `tracker.records` are discarded after response return (persisted telemetry relies solely on `logger.info` and `audit_logs`); **Langfuse** is not yet integrated.
13. **Direct `httpx2` Import Without Top-Level Pin & Starlette Warning** ([gemini.py](../../backend/app/ai/providers/gemini.py#L9), [security-and-privacy.md](../../docs/security-and-privacy.md#L108)) — `httpx2` is imported directly from `google-genai`'s environment rather than listed explicitly in `backend/requirements.txt`, and `TestClient` emits `StarletteDeprecationWarning`.
14. **Documentation Drift & Minor Code Comments** — `README.md:5` reports Phase 2; `security-and-privacy.md:3` banner says Phase 1 Baseline; `audio_validation.py:124` comment mentions `webm/ogg` group not present in `compatible_groups` (`L125-L129`); `intake_service.py:443,764` passes `raise_on_audit_failure=False` (documented difference from `audit_bridge.py:222`).
15. **Uncommitted Multi-Subphase Working Tree + Untracked Helper Scripts** — Phase 4.1, Phase 4.2, and temporary scripts (`apply_phase42_pg_migration.py`, `run_pg_tests_1_4.py`) coexist uncommitted in the working tree.

---

## 9. Current Status, Phase 4.3 Readiness & Next Steps

### A. Verified Achievements
- **36-endpoint FastAPI backend** across 9 domain routers + `/health`, protected by Argon2id, HS256 JWT + `token_version` revocation, RBAC, correlation UUIDv4 middleware, and single-process rate limiting.
- **6 reversible Alembic migrations** spanning 10 application tables, synthetic catalog ingestion (`20` departments, `30` categories, `800` historical cases), PostgreSQL PL/pgSQL & SQLite triggers (`grievances`, `grievance_assignments`, `grievance_status_history`, `audit_logs`), and 11-language support.
- **Hardened concurrency & privacy model** featuring `users -> grievances -> grievance_assignments` lock ordering, protected-read TOCTOU DTO materialization, `identity_hiding` masking for both Officers & Admins, oracle-safe audit log queries, and verified least-privilege `grs_app_runtime` design.
- **Phase 4.1 & 4.2 AI + Multilingual UI** with strict Pydantic v2 contracts, fail-closed model allowlists, exponential backoff retries, policy-aware PII redaction, prompt-injection delimiters, magic-byte audio validation, Bhojpuri ASR truthfulness guard, explicit citizen confirmation gate, and Vitest-tested React UI.

### B. Outstanding Work
- Remove or exclude temporary helper scripts (`backend/apply_phase42_pg_migration.py`, `backend/run_pg_tests_1_4.py`; enforce `--tb=short` if any runner is retained) and commit Phase 4.1 + Phase 4.2 + Findings A–C cleanly to `main`.
- Perform optional manual live-key smoke & dialect quality evaluation against real `GEMINI_API_KEY`, plus browser E2E testing when ready.
- Install and verify `pgvector` (server extension on PostgreSQL 18.7 + `pgvector` Python package) before beginning Phase 4.3.
- Implement Phases **4.3–4.12** (Knowledge Base/RAG, Agents, LangGraph, SLA monitoring, Citizen/Officer/Admin UI views, Langfuse observability).

### C. Phase 4.3 Readiness Assessment (Knowledge Base & RAG — NOT STARTED)

**Verdict: `READY WITH BLOCKERS`** — Core AI contracts, governance boundaries, and Findings A–C are verified, **but Phase 4.3 must NOT begin until the uncommitted Phase 4.1–4.2 baseline is committed cleanly and `pgvector` server + Python availability and database enablement are verified.**

- **AI Gateway & Audit Readiness:** **Ready.** `LLMGateway`, `MockLLMProvider`, `PromptRegistry`, `STRICT_PROTECTED` redaction, `AuditAgentName.RAG_AGENT`, `AuditAction.AI_RAG_RETRIEVED`, and `AiRagRetrievedMetadata` (`schemas/audit.py:396-401`) are already defined. Phase 4.3 will add an `EmbeddingGateway` / `EmbeddingProvider` contract with equivalent allowlist/timeout/error normalization guarantees.
- **Database Architecture (`pgvector` Blocker):**
  1. Installing the Python `pgvector` package (`backend/.venv` / `requirements.txt`, currently absent) is separate from installing the PostgreSQL server extension (`vector.control` + server DLL, currently not found in PostgreSQL 18.7 installation directories).
  2. Live `pg_available_extensions` SQL has not been executed and the extension is not confirmed enabled; `grs_migrator` is non-superuser, so PostgreSQL extension enablement (`CREATE EXTENSION IF NOT EXISTS vector;`) may require administrator installation and database-level enablement before migration `0007`.
  3. Dual-dialect SQLite compatibility also requires a clean fallback strategy for unit tests.
- **Official Knowledge-Source & Source Attribution Safeguards:** Category Master + Department Directory provide authoritative policy, while `mock_grievance_history` (800 rows) is explicitly `SYNTHETIC_DEMO` (`data_origin`). Phase 4.3 tables/schemas must separate **official policy/FAQ chunks** from **synthetic historical precedents** with mandatory `source_type`, `source_id`, and `is_synthetic_precedent` attribution so RAG never presents mock outcomes as official policy.
- **Retrieval Privacy & Human Review Boundaries:** Protected `identity_hiding` or `sensitive` live complaints must **never** be indexed into shared public/cross-citizen vector stores alongside citizen PII; retrieval prompts must exclude protected vault fields and treat retrieved historical chunks as untrusted advisory context only.
- **Evaluation Strategy:** `docs/evaluation-plan.md:20` already targets `Recall@K`, `MRR`, and configurable similarity thresholds; a small labeled synthetic query-to-category/precedent golden set should accompany 4.3.

### D. Prioritized, Dependency-Aware Roadmap

1. **P0 — Harden & Fix Identified Phase 4.2 Correctness & Contract Issues (Validated in Section 10):**
   - Consolidate `confirm_and_submit_intake_draft` under one draft row lock / atomic transaction (`intake_service.py` + internal helper in `grievance_service.py`) to close the distinct-key confirmation race, and add concurrent PG + SQLite regression tests.
   - Fix `IntakeWorkspace.tsx` `handleConfirmSubmission()` to detect/flush dirty edits (or require saving first) and call `syncDraftToForm(confirmed.draft)` after confirmation, plus add Vitest regression tests.
   - Align `CategoryOption.responsible_department` (`frontend/src/types/intake.ts:47`, `IntakeWorkspace.test.tsx:36`) with `CategoryCitizenResponse` (`catalog.py:22`), and harden `run_pg_tests_1_4.py:43` with `--tb=short`.
   - Optionally check/enforce compressed audio duration or remove misleading `webm/ogg` comment in `audio_validation.py`.
2. **P1 — Commit Phase 4.1 & Phase 4.2 Cleanly + Refresh Docs:** Remove or exclude temporary scripts (`apply_phase42_pg_migration.py`, `run_pg_tests_1_4.py`), update stale Phase headers in `README.md` and `docs/security-and-privacy.md`, and commit Phase 4.1 and Phase 4.2 cleanly.
3. **P1 — Optional Live Gemini Verification:** Run a minimal non-CI manual verification script (with real `GEMINI_API_KEY` in `.env`) testing `GeminiLLMProvider` structured extraction and `GeminiSpeechProvider` across priority languages + Bhojpuri uncertainty handling.
4. **P2 — Phase 4.3 (Knowledge Base & Hybrid RAG):** Verify `pgvector` availability on PG 18.7, create migration `0007` (`knowledge_documents` / `precedent_embeddings` with `source_origin` attribution and SQLite-safe fallback), add embedding gateway contract + `rag_agent` (`AI_RAG_RETRIEVED`), and measure Recall@K / MRR on synthetic evaluation pairs.
5. **P3 — Phase 4.4–4.11 & Full Portal UI:** Implement Policy Analysis, Routing Advisor, Duplicate Detection, Resolution Recommendation, Citizen Comms, LangGraph orchestration with human-in-the-loop checkpoints, Langfuse sink integration, and Citizen/Officer/Admin React dashboards.

---

## 10. Follow-Up Audit Correction & Finding Validation (Phase 4.2)

### 10.1 Corrected PostgreSQL Integration Verification Chronology

The live PostgreSQL verification timeline on `127.0.0.1:55432/grievance_test` progressed across three distinct events:
1. **Earlier Environment Failure (Resolved):** After [apply_phase42_pg_migration.py](../../backend/apply_phase42_pg_migration.py) upgraded `grievance_test` to `0006_phase4_intake_drafts` and granted privileges on `intake_drafts` and `intake_turns`, an initial `run_pg_tests_1_4.py` invocation passed all `grs_migrator` preflight checks (`0006`, 11 `public` tables, `20/30/800` catalog rows) and aborted at [test_postgres_integration.py](../../backend/tests/test_postgres_integration.py#L285) with `FATAL: password authentication failed for user "grs_app_runtime"`.
2. **Credential Correction:** Runtime credentials for `grs_app_runtime` were corrected in the PostgreSQL environment.
3. **Subsequent Full Pass (`14/14`):** Running `run_pg_tests_1_4.py` after credential correction succeeded cleanly with **`14 passed in 17.23s` (`Exit code: 0`)**, validating all 14 PostgreSQL integration tests including Test 13 (Phase 4.1 AI audit bridge) and Test 14 (Phase 4.2 multilingual intake drafts, `'bho'` constraint, JSONB containment, confirmation link, and `intake_*` runtime least privilege).

---

### 10.2 Resolution Status of Reported Phase 4.2 Findings (Findings A, B, C)

> *Note: Section 10.2 preserves the original confirmed defects from the Phase 4.2 audit alongside their subsequent **uncommitted** fixes and verification evidence.*

| Finding | Resolution Verdict | Severity | Primary Source Location | Regression Test Status |
|---|---|---|---|---|
| **Finding A:** Intake confirmation two-transaction race | **IMPLEMENTED & VERIFIED (Uncommitted)** | **High** | [intake_service.py](../../backend/app/services/intake_service.py#L986-L1141), [grievance_service.py](../../backend/app/services/grievance_service.py#L221-L350) | **Yes** — SQLite concurrency test (`test_phase4_intake.py:756-931`) + user-executed live PG Test 15 (`test_pg_phase42_concurrent_intake_confirmation_atomic`, `15/15` passed) |
| **Finding B:** Unsaved frontend edits ignored & retained in UI during confirmation | **IMPLEMENTED & VERIFIED (Uncommitted)** | **Medium** | [IntakeWorkspace.tsx](../../frontend/src/components/IntakeWorkspace.tsx#L119-L184,L308-L375) | **Yes** — Vitest regression tests (`IntakeWorkspace.test.tsx`, `7/7` passed) covering dirty auto-PATCH, failure preservation, retry, unchanged skip, post-confirm sync, and `useRef` double-click protection |
| **Finding C:** Department DTO mismatch (`responsible_department` & `default_priority`) | **IMPLEMENTED & VERIFIED (Uncommitted)** | **Medium** | [intake.ts](../../frontend/src/types/intake.ts#L42-L51) vs [catalog.py](../../backend/app/schemas/catalog.py#L13-L25) | **Yes** — Vitest regression test (`IntakeWorkspace.test.tsx:1026-1099`); `responsible_department_name` removed |

---

#### Finding A — Intake Confirmation Transaction Race (**CONFIRMED**)

- **Exact Code Inspection ([intake_service.py](../../backend/app/services/intake_service.py#L925-L1015), [grievance_service.py](../../backend/app/services/grievance_service.py#L167-L333)):**
  1. **Unlocked initial read (`intake_service.py:925-930`):** Calls `_get_owned_draft(db, ..., lock=False)` while `draft.status == 'READY_FOR_REVIEW'`. Because `status` is not yet `CONFIRMED_SUBMITTED`, the already-submitted guard at `L973-990` is bypassed by concurrent callers.
  2. **Transaction 1 (`intake_service.py:992-997` → `grievance_service.py:248-294`):** `submit_grievance()` creates `Grievance`, `GrievanceStatusHistory`, and `AuditLog(GRIEVANCE_SUBMITTED)` inside `sqlite_write_ctx(db)` and calls **`db.commit()` at `grievance_service.py:294`**. TX 1 is now committed independently of `intake_drafts`.
  3. **Transaction 2 (`intake_service.py:999-1014`):** Acquires a new `sqlite_write_ctx(db)` block, locks `intake_drafts` (`lock=True`), checks `if locked_draft.submitted_grievance_id is None:` (`L1006`), sets `status='CONFIRMED_SUBMITTED'` and `submitted_grievance_id = grievance.grievance_id`, and calls **`db.commit()` at `L1012`**.
- **Does Phase 3 Idempotency Protect This Flow?**
  - **Same `Idempotency-Key` (double-click / network retry): YES.** `uq_grievances_citizen_idempotency_key` (`grievance_service.py:295-308`) guarantees at most one `Grievance` row is created; the losing worker gets `is_replay=True` and `L1006` preserves the single link cleanly.
  - **Different `Idempotency-Key` headers (two tabs, fresh client UUIDs, or crash between `L997` and `L1012`): NO.** Both workers generate distinct keys (`key-A != key-B`), so `uq_grievances_citizen_idempotency_key` does NOT trigger! Both workers commit separate grievances (`Grievance A` and `Grievance B`). In TX 2, Worker 1 links `Grievance A`; Worker 2 sees `locked_draft.submitted_grievance_id is not None`, silently skips `L1006`, returns HTTP `201` containing `draft.submitted_grievance_id = Grievance A` paired with `grievance = Grievance B`, leaving `Grievance B` permanently orphaned as a duplicate submission!
- **Reproduction Steps:**
  1. Create and complete an intake draft `D1` (`READY_FOR_REVIEW`).
  2. Issue two concurrent `POST /api/v1/intake/drafts/{D1}/confirm` requests with `Idempotency-Key: k1` and `Idempotency-Key: k2` (e.g., two worker threads synchronizing right before `submit_grievance()` commits or pausing TX 2).
- **Expected Behavior:** Only one `Grievance` row is created for `D1`; the second concurrent distinct-key confirmation returns `409 Conflict` cleanly.
- **Actual Behavior:** Two `Grievance` rows (`G1`, `G2`) commit to PostgreSQL; Worker 2 returns `201` with mismatched `draft.submitted_grievance_id == G1` and `grievance.grievance_id == G2`.
- **Existing Coverage & Missing Regression Tests:**
  - *Existing:* `test_phase4_intake.py:378-405` verifies sequential same-key replay (`200`) and post-commit different-key `409`; PG Test 14 (`test_postgres_integration.py:3942-3952`) runs sequentially.
  - *Missing:* Two-connection PostgreSQL concurrency test calling `confirm_and_submit_intake_draft` simultaneously with distinct `Idempotency-Key` values + simulated TX failure recovery test.
- **Minimal Safe Fix:** Lock `intake_drafts` (`SELECT ... FOR UPDATE` inside `sqlite_write_ctx`) **before** inserting into `grievances`, share one atomic commit across `Grievance`, `GrievanceStatusHistory`, `AuditLog`, and `IntakeDraft` (e.g., via an internal transaction helper in `grievance_service.py` so `sqlite_write_lock` is not re-entered), and recheck `locked_draft.status == CONFIRMED_SUBMITTED` under that lock.

---

#### Finding B — Unsaved Frontend Edits During Confirmation (**CONFIRMED**)

- **Exact Code Inspection ([IntakeWorkspace.tsx](../../frontend/src/components/IntakeWorkspace.tsx#L117-L136,L260-L310,L664-L685)):**
  - Form edits mutate local React state (`editCategoryId`, `editTitle`, `editDescription`, `editTranscript`, `editConfirmedLang`, `editTaluka`, `editLocality`, `editDistrict`, `editState`), which only persist to PostgreSQL when *"Save Draft Changes"* (`handleSaveEdits`, `L260-L285`) executes `PATCH /api/v1/intake/drafts/{id}`.
  - `handleConfirmSubmission()` (`L287-L310`) validates only `explicitConfirmChecked` (`L289`), immediately calls `confirmIntakeDraft(token, draft.draft_id, idempotencyKey)` (`{ confirm_submission: true }`), and then sets `setDraft(confirmed.draft)` (`L298`) **without calling `syncDraftToForm(confirmed.draft)`**.
  - **Additional Defect Observed (`L298` + `L689-L702`):** Because `setDraft(confirmed.draft)` is called instead of `syncDraftToForm(confirmed.draft)`, the disabled post-confirmation form inputs retain the citizen's unsubmitted local edits on screen while the receipt card omits `title`, `complaint_text`, `taluka`, and `locality`.
- **Reproduction Steps:**
  1. Generate a draft in `IntakeWorkspace` (`broad_location_locality = "Shirpur"`).
  2. Type `"Shirpur Ward 2"` into *Village / Locality* without clicking *"Save Draft Changes"*.
  3. Check the explicit confirmation checkbox and click *"Confirm & Submit Grievance"*.
- **Expected Behavior:** Either dirty form edits block confirmation with a clear prompt to save first, or confirmation flushes `patchIntakeDraft(...)` before `confirmIntakeDraft(...)`; post-submit UI matches persisted grievance fields exactly.
- **Actual Behavior:** Backend receives only `{ confirm_submission: true }` and submits `"Shirpur"` (stale DB draft state); frozen UI form still displays `"Shirpur Ward 2"`.
- **Existing Coverage & Missing Regression Tests:**
  - *Existing:* `IntakeWorkspace.test.tsx:322-335` explicitly clicks *"Save Draft Changes"* before checking the confirmation checkbox.
  - *Missing:* Vitest regression test editing a draft input without saving and verifying dirty-state handling on *"Confirm & Submit Grievance"* plus receipt/UI consistency.
- **Minimal Safe Fix:** Compute a `hasUnsavedChanges` boolean comparing `edit*` values against `draft.*` (plus fallback-language handling); disable/warn or auto-flush `patchIntakeDraft` inside `handleConfirmSubmission` (preserving separate explicit confirm step only after save succeeds), and call `syncDraftToForm(confirmed.draft)` upon confirmation.

---

#### Finding C — Department DTO Mismatch (**CONFIRMED Type-Contract Defect; Dormant Runtime Bug**)

- **Exact Code Inspection ([catalog.py](../../backend/app/schemas/catalog.py#L13-L44), [intake.ts](../../frontend/src/types/intake.ts#L42-L50), [intakeClient.ts](../../frontend/src/api/intakeClient.ts#L90-L95), [IntakeWorkspace.tsx](../../frontend/src/components/IntakeWorkspace.tsx#L558-L562), [IntakeWorkspace.test.tsx](../../frontend/src/components/IntakeWorkspace.test.tsx#L29-L40)):**
  - Backend `GET /api/v1/categories` serializes `CategoryCitizenResponse` (`catalog.py:13-25`) containing **`responsible_department: str`** (`L22`) and **`default_priority: str`** (`L24`).
  - Frontend `CategoryOption` (`intake.ts:42-50`) declares **`responsible_department_name: string`** (`L47`) and omits `default_priority`.
  - `IntakeWorkspace.tsx:558-562` renders `${cat.category_id} — ${cat.category}: ${cat.subcategory}`, so it **does not dereference `responsible_department_name` at runtime today**. However, TypeScript type-checking compiles cleanly against a non-existent property, and `SAMPLE_CATEGORIES` in `IntakeWorkspace.test.tsx:36` repeats the wrong field name.
- **Reproduction Steps:** Read `cat.responsible_department_name` in `IntakeWorkspace.tsx` (e.g., to display department next to category options) and execute against live FastAPI `GET /api/v1/categories`.
- **Expected Behavior:** Frontend `CategoryOption` accurately matches backend `CategoryCitizenResponse` JSON keys (`responsible_department`, `default_priority`).
- **Actual Behavior:** `tsc -b` succeeds, Vitest passes (due to matching mock typo), while at runtime against FastAPI `cat.responsible_department_name` evaluates to `undefined`.
- **Existing Coverage & Missing Regression Tests:**
  - *Existing:* `test_categories_and_departments.py` tests backend `CategoryCitizenResponse`; `IntakeWorkspace.test.tsx:36` mocks `responsible_department_name`.
  - *Missing:* Contract alignment test / corrected Vitest fixture using `responsible_department` + `default_priority`.
- **Minimal Safe Fix:** Rename `responsible_department_name` → `responsible_department` (and add `default_priority: string`) in [intake.ts](../../frontend/src/types/intake.ts#L42-L50) and [IntakeWorkspace.test.tsx](../../frontend/src/components/IntakeWorkspace.test.tsx#L29-L40).

---

## 11. Post-Commit Addendum: Phase 4.3 Intelligent Triage & Department Routing (Committed at `d52d3dd`)

- **Baseline Commit:** Phases 1–4.2 and Findings A–C were committed cleanly at `94d27d7` (`feat: add Phase 4.1 AI core and Phase 4.2 multilingual voice intake`).
- **Phase 4.3 Implementation (Committed at `d52d3dd`):** See [ADR 0005](../architecture-decisions/0005-phase4-intelligent-triage-and-routing.md).
  - Migration `0007_phase43_triage_routing` creates `grievance_triage_recommendations` without altering `0003` grievance immutability triggers.
  - Reuses `LLMGateway`, `PromptRegistry` (`triage.classify_and_route@v1`), and `redact_grievance_text()` (`STRICT_PROTECTED` for sensitive/identity-hiding cases) outside DB locks.
  - Deterministic policy layer (`backend/app/ai/triage_policy.py`) validates category/department taxonomies, enforces `P1`/`P2`/`P3` priority floors (never downgraded for low confidence), triggers mandatory human review (`confidence < 0.70`, `P1`, protected policies, uncertainty notes, cross-department suggestions, fallbacks), blocks auto-reject/auto-close, and provides deterministic fallback on AI failure.
  - Admin-only endpoints: `POST /api/v1/admin/grievances/{grievance_id}/triage`, `GET /api/v1/admin/grievances/{grievance_id}/triage`, and `POST /api/v1/admin/grievances/{grievance_id}/triage/{triage_id}/review` (`ACCEPT`/`MODIFY`/`REJECT`; `ACCEPT` rejects override fields with `422`) under `users -> grievances` lock order with `token_version` revalidation and PII-safe audits (`AI_TRIAGE_REQUESTED`, `AI_TRIAGE_GUARDRAIL_APPLIED`, `AI_TRIAGE_REVIEW_REQUIRED`, `AI_TRIAGE_REVIEWED`, `AI_GATEWAY_EXECUTED`, `AI_ASSIGNMENT_RECOMMENDED`).
  - Final Phase 4.3 commit: `d52d3dd17c759f13889bacd9da2a0f4104c93995` (22 files, `2371 insertions(+), 21 deletions(-)`).
- **Reported Offline Verification:** Backend `161 passed, 15 skipped, 0 failed` (`18 passed` focused triage + audit); Alembic head `0007_phase43_triage_routing`; Frontend Vitest `7/7`, build passed, `oxlint` `0 warnings / 0 errors`.
- **Remaining Pending Verification:** Live PostgreSQL migration `0007` + `grs_app_runtime` grants on `grievance_triage_recommendations` + 15 PG integration tests, and live `GEMINI_API_KEY` API verification. SQLite verification does not prove PostgreSQL migration correctness. Not production-ready.

---

## 12. Post-Commit Addendum: Phase 4.4 Knowledge Base & Keyword/Lexical RAG (Committed at `5455c0b`; Hybrid Pending `pgvector`)

- **Implementation (Committed at `5455c0b`):** See [ADR 0006](../architecture-decisions/0006-phase4-knowledge-base-and-rag.md).
  - Migration `0008_phase44_knowledge_rag` adds `knowledge_documents` and `knowledge_chunks` with version uniqueness, SHA-256 length checks, `source_origin`, `access_scope`, `status`, and `embedding_status` constraints (`FK RESTRICT`).
  - Honest `pgvector` status detection reports `KEYWORD_ONLY_PGVECTOR_UNAVAILABLE` (`semantic_retrieval_available=False`, `embedding_status="PENDING_PGVECTOR"`) because `pgvector` is absent from both `backend/.venv` and PostgreSQL 18.7 (`0` `*vector*` files). Includes deterministic, unit-tested `reciprocal_rank_fusion()` ready for future hybrid retrieval.
  - Six routes under `/api/v1`: Admin KB ingestion/list/version history/diagnostics (`/admin/knowledge/*`) and Officer/Admin RBAC-scoped search & grounded RAG Q&A (`/knowledge/search`, `/knowledge/rag-query`) with cross-dept `403`, strict citation validation (stripping fabricated IDs), low-evidence refusal, conflict detection, and PII-safe audits (`AI_KB_DOCUMENT_INGESTED`, `AI_RAG_CITATION_VALIDATION_FAILED`, `AI_RAG_ACCESS_DENIED`).
- **Verified Offline Results:**
  - Focused RAG tests: `6 passed in 12.55s`.
  - Full backend offline suite: `167 passed, 15 skipped, 0 failed` (`234.05s`).
  - Frontend checks: Vitest `7 passed (7)`, `tsc -b && vite build` passed (`540ms`), `oxlint` `0 warnings / 0 errors`.
  - Alembic head: `0008_phase44_knowledge_rag (head)`; offline PostgreSQL DDL compiled cleanly for `0007 -> 0008`.
- **Remaining Pending Verification:** Live PostgreSQL migrations `0007` & `0008`, `grs_app_runtime` grants, 15-test live PG integration suite, `pgvector` installation & semantic retrieval, live `GEMINI_API_KEY` RAG verification, and Officer/Admin UI. Not production-ready.

---

## 13. Post-Commit Addendum: Phase 4.5 Deterministic Duplicate Grievance Detection & Grouping (Committed at `1e42048`)

- **Implementation (Committed at `1e42048`):** See [ADR 0007](../architecture-decisions/0007-phase4-duplicate-detection.md).
  - Migration `0009_phase45_duplicate_detection` adds `duplicate_groups` and `duplicate_group_members` (`FK RESTRICT`, `UNIQUE (group_id, grievance_id)`) without altering `grievances` or `0003` immutability triggers.
  - Includes independent audit remediations: all-member RBAC/clearance enforcement, `existing_group_id` non-leakage, lock-safe denial auditing outside non-reentrant `sqlite_write_lock`, `PROTECTED` retention, and PII-like token filtering in `matching_reasons`.
- **Verified Offline Results:** Full backend suite `172 passed, 15 skipped, 0 failed` (`245.78s`).

---

## 14. Post-Commit Addendum: Phase 4.6 SLA Intelligence, Mock Escalation, Dispute Lifecycle, Optional Langfuse & Operational UI (Uncommitted)

- **Implementation (Uncommitted):** See [ADR 0008](../architecture-decisions/0008-phase4-sla-escalation-observability-and-ui.md).
  - Migration `0010_phase46_sla_escalations` (`down_revision = "0009_phase45_duplicate_detection"`) adds `sla_escalations` with `CHECK is_mock_dispatch IS TRUE` and partial unique index `uq_sla_escalations_one_active`.
  - Pure deterministic SLA engine (`backend/app/ai/sla_engine.py`), RBAC-scoped `GET /api/v1/sla/alerts` and mock-only `POST /api/v1/grievances/{grievance_id}/escalate`, atomic `_resolve_active_sla_escalations()` on `RESOLVED`/`CLOSED`/`REJECTED`, optional failure-isolated Langfuse sink (`backend/app/ai/observability.py`), and role-based React `OperationsWorkspace`.
- **Verified Offline Results (Stage 6 — `PASS WITH LIMITATIONS`):**
  - Backend full suite: `187 passed, 15 skipped, 0 failed` (`235.79s`).
  - Frontend: Vitest `12 passed (12)`, `tsc -b && vite build` passed (`263ms`), `oxlint` `0 warnings / 0 errors`.
  - Alembic head: `0010_phase46_sla_escalations (head)`; offline PG DDL compiled cleanly for `0009 -> 0010`.
- **Explicitly Unverified:** Live PostgreSQL (`0007`–`0010`), live Langfuse, live Gemini, `pgvector`, and browser E2E tests. Not production-ready.
