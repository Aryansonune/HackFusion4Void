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
- **Verification Boundary:** SQLite test runs verify schema `CHECK` constraints, `FOREIGN KEY` restrictions, `UNIQUE` idempotency enforcement, and SQLite immutability triggers, and **do not** constitute verification of live PostgreSQL trigger execution or PostgreSQL runtime role privileges.
