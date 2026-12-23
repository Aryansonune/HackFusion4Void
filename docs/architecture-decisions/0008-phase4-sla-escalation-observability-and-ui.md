# ADR 0008: Phase 4 Section 4.6 SLA Intelligence, Mock Escalation, Dispute Lifecycle, Optional Langfuse & Operational UI

- **Status:** Accepted (Phase 4, Section 4.6 — Uncommitted)
- **Date:** 2026-12-23

## Context & Problem

After Phase 4.5 (`1e42048`, Deterministic Duplicate Detection & Grouping), the platform needed:
1. Deterministic SLA breach-risk calculation using immutable submission snapshots (`created_at`, `sla_due_at`, `policy_sla_days`).
2. Active SLA alerts and duplicate-safe, audited mock escalation (zero external HTTP dispatch).
3. Lifecycle consistency so closing/resolving/rejecting a grievance resolves active SLA escalations without deleting history or auto-escalating on reopen.
4. Optional, privacy-safe Langfuse observability plugged into the existing `AITelemetryTracker`.
5. A role-based Officer/Admin operational workspace preserving the existing Citizen intake UI.

## Decision

1. **Pure Deterministic SLA Engine (`backend/app/ai/sla_engine.py`):**
   - Prefers immutable `sla_due_at` snapshot (falling back to `created_at + timedelta(days=policy_sla_days)` only if `sla_due_at` is `None`).
   - Enforces timezone-aware UTC inputs (`UTCDateTime` convention: naive timestamps raise `ValueError`), clamps `elapsed_hours >= 0.0`, allows negative `remaining_hours` when breached, and classifies from most severe to least severe using exact unrounded utilization:
     - `> 1.00`: `BREACHED`
     - `>= 0.90 and <= 1.00`: `HIGH_BREACH_RISK`
     - `>= 0.70 and < 0.90`: `AT_RISK`
     - `< 0.70`: `NORMAL`
   - Zero DB writes, LLM calls, audit writes, network requests, or input mutation.

2. **Persistent Mock Escalation (`0010_phase46_sla_escalations`, `action_webhook_service.py`, `sla_actions.py`):**
   - Added `sla_escalations` (`ON DELETE RESTRICT` FKs, zero PII/complaint text, `CHECK is_mock_dispatch IS TRUE`, `CHECK dispatch_outcome IN ('MOCK_DISPATCHED')`).
   - Partial unique index `uq_sla_escalations_one_active` on `(grievance_id, action_type) WHERE status = 'ACTIVE'` guarantees DB-level idempotency across concurrent writers (`IntegrityError` → `409 Conflict`).
   - Routes:
     - `GET /api/v1/sla/alerts` (`OFFICER`, `ADMIN`) — active grievances only, RBAC/dept/sensitive-clearance scoped, severity-first sorted, skips invalid SLA rows cleanly.
     - `POST /api/v1/grievances/{grievance_id}/escalate` (`OFFICER`, `ADMIN`, `201`) — mock dispatch using `DepartmentDirectory.mock_webhook_id`, rejects `RESOLVED`/`REJECTED`/`CLOSED` (`409`), never mutates grievance status.
   - Strict `extra="forbid"` audit schemas (`SLA_ESCALATION_DISPATCHED`, `SLA_ACCESS_DENIED`) with `PROTECTED` retention for sensitive/identity-hiding cases; denial auditing runs strictly outside non-reentrant `sqlite_write_lock` after `db.rollback()`.

3. **Dispute & Escalation Lifecycle Consistency (`backend/app/services/lifecycle_service.py`):**
   - Reuses existing Phase 3 endpoints (`POST /api/v1/grievances/{grievance_id}/dispute`, `POST /api/v1/admin/grievances/{grievance_id}/adjudicate`, `GET /api/v1/{officer|admin}/grievances?status=DISPUTED`) with no duplicate endpoints.
   - Atomic `_resolve_active_sla_escalations()` marks active escalations `RESOLVED` when a grievance transitions to `RESOLVED`, `CLOSED`, or `REJECTED`, preserving history and never auto-escalating on `REOPEN`.

4. **Optional Langfuse Observability (`backend/app/ai/observability.py`, `config.py`):**
   - Disabled by default (`LANGFUSE_ENABLED=false`), optional lazy SDK import (zero new mandatory dependency).
   - Extends `AITelemetryTracker.register_sink(...)` with closed `ALLOWED_TRACE_METADATA_KEYS` allowlist, complete suppression when `policy_sensitive` or `policy_identity_hiding` is `True`, and failure isolation for init/export/flush errors.
   - `build_langfuse_trace_url(...)` requires explicit configuration and `authorized=True`.

5. **Role-Based Officer/Admin Operational UI (`frontend/src/components/OperationsWorkspace.tsx`, `App.tsx`):**
   - Preserves Citizen `IntakeWorkspace` unchanged; unknown roles fail closed to an `Unsupported Role` view.
   - Displays backend-authoritative SLA alerts, explicit **Mock Escalate** confirmation dialog (`useRef` double-click guard, clear `409`/`403`/`404` handling), read-only `OFFICER` disputed cases, `ADMIN`-only `REOPEN`/`CLOSE`/`REJECT` adjudication with explicit confirmation and required summaries, and on-demand lifecycle **History** view.

## Known Gaps & Unverified Integrations

- Live PostgreSQL (`grievance_test`) migrations `0007`–`0010`, `grs_app_runtime` grants, and 15-test live PG integration suite are **unverified**.
- Live Langfuse SDK/deployment, live `GEMINI_API_KEY` calls, `pgvector` semantic retrieval, and browser E2E tests are **unverified**.
- Dedicated escalation-history list API and dispute `reason` projection on list endpoints remain future enhancements.
- Pre-existing duplicate `/{grievance_id}/triage*` route definitions remain in `backend/app/api/v1/admin_grievances.py`.
