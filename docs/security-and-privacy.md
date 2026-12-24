# Security and Privacy Architecture

> **Status:** Phases 1–4.5 Committed (`1e42048`); Phase 4.6 SLA Intelligence, Mock Escalation, Dispute Lifecycle, Optional Langfuse & Operational UI Implemented (Uncommitted); Stage 6 Verdict: `PASS WITH LIMITATIONS`. Not a production-readiness certification.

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
  - Phase 4 downstream agent workflows (Section 4.3+ Knowledge Base / RAG / `pgvector`, Policy, Routing, Duplicate Detection, Investigation, Resolution, and LangGraph orchestration) remain unimplemented and untested; Sections 4.1 and 4.2 establish the AI Core gateway, redaction, prompt registry, audit bridge, and conversational text/voice intake.

## 9. Phase 4 Section 4.1 AI Core Security, Privacy & Audit Controls

- **Fail-Closed Model & Key Configuration (`backend/app/config.py`, `backend/app/ai/config.py`):**
  - `GEMINI_API_KEY` is stored outside source control, handled with `repr=False` and Pydantic `SecretStr`, and required only when `AI_PROVIDER=gemini` (failing cleanly via `AIConfigurationError` if missing or still set to a placeholder).
  - Outbound requests via `LLMGateway` validate requested models case-sensitively against `AIConfig.approved_models` (`AI_APPROVED_MODELS`) before invoking any provider (both `GeminiLLMProvider` and `MockLLMProvider` obey the allowlist identically). Empty allowlists fail closed.
  - Telemetry collectors (`AITelemetryTracker`), error normalizers (`normalize_exception`), and `AuditLog` entries strip credential fragments (`AIza...`, `Bearer ...`, JWTs, API key parameters) and never store raw prompts or citizen PII.
- **Deterministic PII Minimization (`backend/app/ai/redaction.py`):**
  - Prior to outbound LLM calls, `redact_text()` / `redact_grievance_text()` mask emails, Indian mobile numbers, 12-digit Aadhaar-like numbers, PAN numbers, labeled government/citizen/bank identifiers, and credential patterns while preserving civic complaint details (`Ward`, rupee amounts, years).
  - Sensitive (`policy_sensitive=True`) or identity-hiding (`policy_identity_hiding=True`) grievances escalate automatically to `RedactionMode.STRICT_PROTECTED`, additionally stripping raw UUIDs and explicit self-identifying name/address phrases across English, Hindi (Devanagari/transliterated), and Marathi.
  - **Known Redaction Boundaries:** Regex redaction is deterministic and bounded; unstructured personal names lacking cue phrases or informal spellings may not always match, so DB-level `identity_hiding` projections and officer clearance enforcement remain the primary confidentiality boundary.
- **Prompt Injection Boundary (`backend/app/ai/prompt_registry.py`):**
  - System instructions are registered separately from untrusted user text templates; `PromptRegistry` rejects system templates referencing user variables and strips control bytes and spoofed `<untrusted_grievance_data>` closing delimiters before formatting `user_content`.
- **Phase 3 Audit Bridge (`backend/app/ai/audit_bridge.py`):**
  - Registers strict allowlisted metadata schema `AiGatewayExecutedMetadata` (`extra="forbid"`) via `register_audit_event_schema("AI_GATEWAY_EXECUTED", ...)` into `AUDIT_EXTENSION_SCHEMAS` with a deterministic summary template, leaving `AUDIT_METADATA_SCHEMAS` unchanged for Phase 3.
  - Records AI successes inside caller transactions via `audit_service.add_success_audit(..., actor_type=AuditActorType.AI_SYSTEM, actor_user_id=None)` and isolated failures after rollback via `audit_service.record_business_failure_audit(..., raise_on_persist_error=True)` (default in `record_gateway_failure_audit`) so AI audit persistence failures fail loudly rather than being hidden silently, while enforcing `PROTECTED` retention for sensitive/identity-hiding cases and `approved_audit_model_names` validation without bypasses.
  - PostgreSQL integration Test 13 (`test_pg_phase4_ai_audit_bridge_integration` in `backend/tests/test_postgres_integration.py`) covers PostgreSQL `JSONB` persistence, `PROTECTED` retention & zero-PII guarantees, unapproved-model `SYSTEM` blocking, rollback & failure-isolation semantics, and `grs_app_runtime` least-privilege `audit_logs` enforcement (requires interactive execution via `run_pg_tests_1_4.py` against `grievance_test`).
- **Test Commands (from `backend/`):**
  - **Default SQLite & Safety-Guard Suite** (with `PG_TEST_MIGRATOR_URL` and `PG_TEST_RUNTIME_URL` unset; all 14 PostgreSQL integration tests skip safely):
    ```powershell
    .\.venv\Scripts\python.exe -m pytest -q
    ```
  - **Opt-In Live PostgreSQL Integration Suite** (requires explicit opt-in credentials via `PG_TEST_MIGRATOR_URL` and `PG_TEST_RUNTIME_URL` targeting strictly `127.0.0.1:55432/grievance_test` with no URL query strings or fragments, validated by `backend/tests/pg_test_guards.py` and supplied via an interactive `getpass()` runner or ephemeral child environment variables):
    ```powershell
    .\.venv\Scripts\python.exe -m pytest tests/test_postgres_integration.py -v
    ```
  - **Known Non-Blocking Warning:** Both test suites currently emit one existing `StarletteDeprecationWarning` from `fastapi/testclient.py` (`Using httpx with starlette.testclient is deprecated; install httpx2 instead.`).

## 10. Phase 4 Section 4.2 Multilingual Text & Voice Intake Controls

- **Audio Upload Validation & Ephemeral Handling (`backend/app/ai/speech/audio_validation.py`, `backend/app/api/v1/intake.py`):**
  - Upload handlers read at most `speech_max_audio_bytes + 1` bytes (`5 MB` default), inspect magic bytes directly from binary headers rather than trusting filenames or `Content-Type`, parse WAV headers to verify positive valid frames within `speech_max_duration_seconds` (`120s` default), process via `tempfile.NamedTemporaryFile(delete=False)` with guaranteed `unlink()` cleanup, and never persist or log raw audio.
- **Draft Ownership & Non-Leakage (`backend/app/services/intake_service.py`, `backend/app/schemas/intake.py`):**
  - All `/api/v1/intake/drafts*` routes require authenticated `CITIZEN` role and filter strictly on `citizen_user_id == current_citizen.user_id` (`404` on other users).
  - Draft JSON projections omit internal `sensitive`, `identity_hiding`, `policy_note`, and `auto_resolution_allowed` fields while applying `STRICT_PROTECTED` redaction before outbound AI calls when a candidate category is protected.
  - AI never directly creates `grievances` or `grievance_assignments` without explicit citizen confirmation; LLM hallucinated category IDs are nullified cleanly, and AI `suggested_urgency` remains non-binding advisory metadata without altering `category_policy.py` priority, SLA, human-review, or no-auto-close invariants.
  - Unsupported Bhojpuri (`bho`) ASR is surfaced honestly (`UNSUPPORTED` capability status and `uncertain` speech detection fallback) with manual transcript editing available; Hindi ASR is never silently relabeled as verified Bhojpuri recognition.
- **Explicit Citizen Confirmation Gate & Atomic Submission (`confirm_and_submit_intake_draft`, `stage_grievance_submission_in_tx`):**
  - Draft generation and refinement never create `grievances` rows. Submission executes exclusively via `POST /api/v1/intake/drafts/{draft_id}/confirm` requiring `confirm_submission=true` (`StrictBool`) and `Idempotency-Key`.
  - Under **Finding A** (implemented, uncommitted), `confirm_and_submit_intake_draft` locks the owned `intake_drafts` row (`SELECT ... FOR UPDATE`), validates replay/conflict idempotency, stages `Grievance` + initial `GrievanceStatusHistory` + `GRIEVANCE_SUBMITTED` audit via `stage_grievance_submission_in_tx()`, links `submitted_grievance_id`, and commits atomically in one transaction (verified in offline SQLite tests and a user-executed 15/15 live PostgreSQL run including `test_pg_phase42_concurrent_intake_confirmation_atomic`).
  - Frontend (`frontend/src/components/AuthPanel.tsx`, `frontend/src/components/IntakeWorkspace.tsx`) stores JWT bearer tokens strictly in React memory, enforces an unchecked-by-default explicit consent checkbox, flushes unsaved edits via `PATCH` before confirmation with failure preservation, and applies a synchronous `useRef` double-click guard (**Finding B**, uncommitted).
- **Remaining Hardening Observations (Non-Blocking Risks / Future Work):**
  - Live `GEMINI_API_KEY` LLM/ASR calls, browser E2E flows, and production deployment remain **NOT VERIFIED**; `pgvector` is not yet installed for Phase 4.3.
  - Compressed audio formats (`MP3`, `OGG`, `WebM`, `MP4/M4A`, `FLAC`, `AAC`) rely on `5 MB` upload caps and optional client `duration_seconds` without server-side container duration parsing.
  - `intake_drafts` relies on service-layer `409` checks and runtime `DELETE` privilege omission rather than DB-level immutability triggers after `CONFIRMED_SUBMITTED`.
  - `backend/run_pg_tests_1_4.py` does not pass `--tb=short` by default unless supplied as an argument.

## 11. Phase 4 Section 4.3 Intelligent Triage & Department Routing Controls

- **Admin-Only Authorization & Lock Ordering (`backend/app/api/v1/admin_grievances.py`, `backend/app/services/triage_service.py`):**
  - `POST /api/v1/admin/grievances/{grievance_id}/triage`, `GET /api/v1/admin/grievances/{grievance_id}/triage`, and `POST /api/v1/admin/grievances/{grievance_id}/triage/{triage_id}/review` require `ADMIN` role (`403` for `CITIZEN`/`OFFICER`).
  - Write paths follow canonical `users -> grievances` row locks with locked `token_version` revalidation (`401` on stale sessions) and reject `CLOSED`/`REJECTED` grievances or already-reviewed recommendations (`409`).
- **Deterministic Policy Guardrails Over Advisory AI (`backend/app/ai/triage_policy.py`):**
  - AI recommendations run strictly outside DB transactions/locks using `STRICT_PROTECTED` redaction when `policy_sensitive` or `policy_identity_hiding` is true.
  - `category_id` and `department_id` are validated against `grievance_category_master` and `department_directory`; missing/unapproved values fall back to authoritative defaults and require human review.
  - Priority (`P1`/`P2`/`P3`) is never lowered below the Category Master / current grievance floor and never downgraded due to low confidence.
  - Mandatory human review triggers on `confidence < triage_low_confidence_threshold` (`0.70` default), `P1` (`triage_high_risk_priorities`), uncertainty notes, cross-department suggestions, protected/sensitive/identity-hiding/human-review-required policies, and deterministic fallback (`fallback_used=True`).
  - `ai_auto_rejected` and `ai_auto_closed` are always `False`; AI never mutates `grievances` directly without an authorized human reviewer `ACCEPT`/`MODIFY` decision.
- **PII-Safe Auditability & Database Integrity (`backend/app/ai/triage_audit.py`, `0007_phase43_triage_routing`):**
  - Strict `extra="forbid"` metadata schemas record `AI_TRIAGE_REQUESTED`, `AI_TRIAGE_GUARDRAIL_APPLIED`, `AI_TRIAGE_REVIEW_REQUIRED`, and `AI_TRIAGE_REVIEWED` alongside `AI_GATEWAY_EXECUTED` and `AI_ASSIGNMENT_RECOMMENDED` (reusing existing `PolicyRuleCode` literals).
  - Raw complaint text, raw audio, emails, phones, API keys, unredacted PII, and full AI prompts are never written to `audit_logs`.
  - Migration `0007_phase43_triage_routing` preserves all `0003` grievance immutability triggers and enforces `CHECK (NOT (fallback_used IS TRUE AND requires_human_review IS FALSE))`.
- **Remaining Verification Gaps:**
  - Live PostgreSQL migration `0007`, `grs_app_runtime` grants on `grievance_triage_recommendations`, and the 15 PG integration tests have **not** yet been run for Phase 4.3.
  - SQLite migration verification does not prove PostgreSQL migration correctness.
  - Live `GEMINI_API_KEY` triage classification quality and latency remain **NOT VERIFIED**.

## 12. Phase 4 Section 4.4 Knowledge Base & Keyword/Lexical RAG Controls (Hybrid Pending `pgvector`)

- **RBAC Scoping & Cross-Department Isolation (`backend/app/api/v1/knowledge.py`, `backend/app/services/rag_service.py`):**
  - Document ingestion, listing, version history, and diagnostics (`/api/v1/admin/knowledge/*`) require `ADMIN` role.
  - Search and grounded RAG Q&A (`/api/v1/knowledge/search`, `/api/v1/knowledge/rag-query`) require `OFFICER` or `ADMIN` role; citizen callers are denied.
  - Officers are restricted to permitted scopes (`PUBLIC_CITIZEN`, `OFFICER_ALL`, and their own department's `OFFICER_DEPARTMENT` documents); cross-department queries fail closed with `403` and record `AI_RAG_ACCESS_DENIED`.
- **Honest `pgvector` Status & Source Attribution (`backend/app/ai/rag_retrieval.py`, `0008_phase44_knowledge_rag`):**
  - `detect_pgvector_status()` honestly reports `KEYWORD_ONLY_PGVECTOR_UNAVAILABLE` (`semantic_retrieval_available=False`, `embedding_status="PENDING_PGVECTOR"`) because `pgvector` is absent from local PostgreSQL 18.7 and `backend/.venv`.
  - All documents carry explicit `source_origin` (`SYNTHETIC_DEMO`, `OFFICIAL_POLICY`, `INTERNAL_SOP`) and `is_synthetic` metadata so demonstration material is never misrepresented as official policy.
- **Strict Citation Validation & Low-Evidence Refusal:**
  - Every citation returned by the RAG LLM call (`rag.grounded_policy_answer@v1`) is validated against retrieved chunk IDs; fabricated/unverified IDs are stripped and audited via `AI_RAG_CITATION_VALIDATION_FAILED`.
  - Insufficient retrieved evidence triggers refusal rather than unsupported speculation; conflicting chunks are flagged.
- **PII-Safe Auditability (`backend/app/ai/rag_audit.py`):**
  - Strict `extra="forbid"` schemas (`AI_KB_DOCUMENT_INGESTED`, `AI_RAG_CITATION_VALIDATION_FAILED`, `AI_RAG_ACCESS_DENIED`) persist only non-PII metadata and deterministic summaries—never raw KB text, complaints, prompts, or credentials.
- **Remaining Verification Gaps:**
  - Live PostgreSQL migration `0008`, `grs_app_runtime` grants on `knowledge_documents`/`knowledge_chunks`, and the 15-test PG integration suite remain **pending**.
  - `pgvector` semantic retrieval is **unavailable** locally; live `GEMINI_API_KEY` RAG calls remain **NOT VERIFIED**.

## 13. Phase 4 Section 4.5 Duplicate Grievance Detection & Grouping Controls

- **Human-Only Grouping & Non-Destructive Preservation (`backend/app/services/duplicate_service.py`, `0009_phase45_duplicate_detection`):**
  - Detection (`POST /api/v1/grievances/{grievance_id}/duplicates/detect`) is strictly advisory (`advisory_only=True`, `auto_action_taken=False`).
  - Grouping (`POST /api/v1/duplicate-groups`, `POST /api/v1/duplicate-groups/{group_id}/members`) requires an authorized `OFFICER` or `ADMIN` human action and never modifies `grievances.status`, `resolution_actor`, `ai_auto_closed`, or original complaint records.
- **RBAC, Department Isolation & Sensitive Clearance:**
  - Citizens are denied (`403`) on all Phase 4.5 endpoints.
  - Officers are strictly restricted to their own `department_id`; protected (`policy_sensitive` or `policy_identity_hiding`) grievances additionally require `can_handle_sensitive=True` (otherwise `403` + `DUPLICATE_ACCESS_DENIED`).
- **PII-Safe Candidate Projections & Auditing (`backend/app/ai/duplicate_audit.py`):**
  - Candidate API responses omit `citizen_user_id` and raw `complaint_text`.
  - Strict `extra="forbid"` schemas (`DUPLICATE_DETECTION_RUN`, `DUPLICATE_GROUP_CREATED`, `DUPLICATE_GRIEVANCE_LINKED`, `DUPLICATE_ACCESS_DENIED`) record only non-PII IDs, counts, thresholds, scores, and reason codes.
- **Remaining Verification Gaps:**
  - Live PostgreSQL migration `0009`, `grs_app_runtime` grants on `duplicate_groups`/`duplicate_group_members`, and the 15-test live PG suite remain **pending**.

## 14. Phase 4 Section 4.6 SLA Alerts, Mock Escalation, Observability & Operational UI Controls

- **Mock-Only Escalation & DB Idempotency (`0010_phase46_sla_escalations`, `action_webhook_service.py`):**
  - Enforces `CHECK is_mock_dispatch IS TRUE` and partial unique index `uq_sla_escalations_one_active` on `(grievance_id, action_type) WHERE status = 'ACTIVE'`; never performs outbound HTTP requests or mutates grievance status.
  - `GET /api/v1/sla/alerts` and `POST /api/v1/grievances/{grievance_id}/escalate` enforce `OFFICER`/`ADMIN` RBAC, department scoping, and sensitive-grievance clearance (`403` + `SLA_ACCESS_DENIED` logged outside non-reentrant `sqlite_write_lock` after `db.rollback()`).
  - `SLA_ESCALATION_DISPATCHED` records receive `AuditRetentionClass.PROTECTED` when touching sensitive/identity-hiding grievances.
  - Active escalations are marked `RESOLVED` atomically when a grievance transitions to `RESOLVED`, `CLOSED`, or `REJECTED` (preserving history; never auto-escalating on `REOPEN`).
- **Optional Langfuse Privacy Allowlist (`backend/app/ai/observability.py`):**
  - Disabled by default (`LANGFUSE_ENABLED=false`, lazy optional SDK); closed `ALLOWED_TRACE_METADATA_KEYS` allowlist drops PII/raw prompts; complete suppression when `policy_sensitive` or `policy_identity_hiding` is `True`; trace URLs require explicit config and `authorized=True`.
- **Frontend Role Isolation (`frontend/src/App.tsx`, `OperationsWorkspace.tsx`):**
  - `CITIZEN` sees only `IntakeWorkspace`; `OFFICER` has read-only dispute visibility (no adjudication controls); `ADMIN` requires explicit confirmation for `REOPEN`/`CLOSE`/`REJECT`; unknown roles fail closed.
- **Verified Live PostgreSQL M2 Status (PG 18.7, `grievance_test` @ `0010_phase46_sla_escalations`):**
  - Ownership of all `6` Phase 4.3–4.6 tables (`grievance_triage_recommendations`, `knowledge_documents`, `knowledge_chunks`, `duplicate_groups`, `duplicate_group_members`, `sla_escalations`) assigned to `grs_migrator`; least-privilege runtime grants applied to `grs_app_runtime` (no `DELETE`, `TRUNCATE`, or `CREATE`).
  - Live PostgreSQL integration suite: **`15 passed in 20.25s`** (`ACTIVE_ADVISORY_LOCKS=0`, catalog `20/30/800` preserved).
- **Still Unverified Integrations:**
  - Live Langfuse deployment, live `GEMINI_API_KEY` calls (placeholder key in `.env`), `pgvector` (`pg_available_extensions` empty on PG 18.7), and browser E2E tests remain **unverified**.

## 13. Phase 4.11 Citizen Communication Intelligence Controls
- **Verified Context Isolation (`backend/app/services/communication_service.py`):**
  - Draft generation reads only citizen-visible status summaries, department/category metadata, active assignment timestamps, and `APPROVED` recommendations (`internal_note`, unapproved recommendations, and other citizens' PII are excluded).
- **Human Approval & Delivery Honesty (`backend/app/services/communication_delivery.py`):**
  - Citizens can access only `APPROVED`, `QUEUED`, or `SENT` records for their own grievances via `GET /api/v1/citizen/grievances/{grievance_id}/communications` (`CitizenCommunicationPublicResponse` strips drafts, review comments, and internal context).
  - `MockCommunicationDeliveryProvider` records `MOCK_DELIVERED` and never claims real SMS, WhatsApp, or email delivery. Env var: `COMMUNICATION_DELIVERY_PROVIDER=mock`.

## 14. Phase 4.12 LangGraph Agent Orchestration Controls
- **PII-Minimized Checkpoints (`backend/app/agents/orchestration/state.py`, `checkpointer.py`):**
  - `OrchestrationState` stores only minimal authorized metadata and stage summaries (no secrets, credentials, raw citizen complaint text, or internal LLM prompts).
- **Mandatory Human-in-the-Loop Gates (`backend/app/agents/orchestration/nodes.py`):**
  - `recommendation_gate_node` and `communication_gate_node` pause via `langgraph.types.interrupt()` and re-verify actual database approval state on resume (never trusting blind boolean flags).
- **RBAC, Department & Sensitive-Case Isolation (`backend/app/agents/orchestration/service.py`):**
  - All `/api/v1/grievances/{id}/workflow*` and `/api/v1/workflows/{id}*` endpoints enforce `OFFICER`/`ADMIN` RBAC, department scope, `can_handle_sensitive` clearance, reauthorization on resume, and non-PII workflow audit events.

## 15. Phase 4.13 Controlled Workflow Automation Controls
- **Bounded Deterministic Rules (`backend/app/agents/automation/rules.py`):**
  - Uses explicit versioned rules (`RULE_SLA_BREACHED_ESCALATION`, `RULE_SLA_AT_RISK_FOLLOW_UP`, `RULE_UNASSIGNED_GRIEVANCE_ROUTING`, `RULE_PENDING_RECOMMENDATION_REVIEW`, `RULE_EVIDENCE_GAP_FOLLOW_UP`, `RULE_COMMUNICATION_DRAFT_REVIEW`) with zero LLM-generated arbitrary execution.
- **Approval-Gated Action Registry (`backend/app/agents/automation/service.py`):**
  - High-impact actions are created in `PROPOSED` state, require authorized `APPROVED` review before execution, revalidate user authorization and non-terminal grievance status at execution time, emit non-PII `AUTOMATION_*` audit events, and prohibit autonomous rejection, closure, or citizen message dispatch.

## 16. Phase 4.14 AI Evaluation & Observability Controls
- **Synthetic-Only Non-Mutating Harness (`backend/app/ai/evals/harness.py`, `dataset.py`):**
  - Evaluation runs execute strictly against the versioned 15-case synthetic dataset (`4.14.0-synthetic-v1`), redact synthetic text via `redact_grievance_text()` before `LLMGateway` calls, and never mutate `grievances` or operational citizen data.
- **RBAC & Bounded Live Execution (`backend/app/api/v1/evaluations.py`):**
  - `CITIZEN` callers are denied (`403`) on all `/api/v1/evaluations/*` and `/api/v1/observability/summary` endpoints.
  - `OFFICER` callers are scoped to their own department and `can_handle_sensitive` clearance and are denied (`403`) from `mode="gemini"` live runs.
  - Live `mode="gemini"` runs require `ADMIN` and are hard-capped at `MAX_LIVE_GEMINI_EVAL_CASES = 3`.
- **Privacy-Safe Telemetry & Langfuse Isolation (`backend/app/ai/observability.py`, `audit.py`):**
  - `EVALUATION_RUN_EXECUTED` and `EVALUATION_ACCESS_DENIED` audit events record non-PII metadata only; `LangfuseTelemetrySink` remains disabled by default (`langfuse_enabled=False`) and suppresses sensitive/identity-hiding traces.
