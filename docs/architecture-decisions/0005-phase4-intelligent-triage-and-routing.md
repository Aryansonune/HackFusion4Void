# ADR 0005: Phase 4 Section 4.3 Intelligent Triage & Department Routing

- **Status:** Accepted (Phase 4, Section 4.3 — Uncommitted)
- **Date:** 2026-12-23

## Context & Problem

After Phase 4.1 (AI Core & Gateway) and Phase 4.2 (multilingual text and voice intake), citizens can create and confirm grievances into the Phase 3 lifecycle engine. However, Admin reviewers still had to manually classify every submitted grievance, choose an operational department, and assign an initial urgency level.

To reduce manual triage burden without weakening Phase 1–3 governance guarantees, the system needed an explainable, auditable, policy-guarded triage and department-routing advisor that:
- Reuses the existing `LLMGateway`, `PromptRegistry`, PII redaction, and `audit_logs` infrastructure (no duplicate AI client).
- Never bypasses `category_policy.py`, `grievance_category_master`, or `department_directory`.
- Never automatically rejects, closes, or performs irreversible mutations on citizen grievances.
- Fails safely when the AI provider is unavailable, times out, or produces invalid output.

## Decision

1. **Dedicated Persisted Recommendation Table (`0007_phase43_triage_routing`):**
   - Added `grievance_triage_recommendations` (linked via `FK RESTRICT` to `grievances`, `users`, `grievance_category_master`, and `department_directory`) with `CHECK` constraints enforcing valid priorities (`P1`/`P2`/`P3`), bounded `ai_confidence` (`0.0`–`1.0`), valid `review_status` (`PENDING_REVIEW`/`ACCEPTED`/`MODIFIED`/`REJECTED`), and `NOT (fallback_used IS TRUE AND requires_human_review IS FALSE)`.
   - Keeps Phase 3 `0003_phase3_grievances` immutability triggers completely intact (`category_id` and `policy_*` snapshot columns are never overwritten).
2. **Lock-Free Advisory Classification (`backend/app/ai/triage_contracts.py`, `prompts/triage.py`, `services/triage_service.py`):**
   - Prompt `triage.classify_and_route@v1` treats grievance title/text inside `<untrusted_grievance_data>` delimiters strictly as untrusted data and returns strict `extra="forbid"` `TriageModelOutput` (`category_id`, `department_id`, `priority`, `confidence`, concise `reasoning_summary`, grounded `evidence`, `recommended_next_step`, `uncertainty_notes`).
   - All redaction (`STANDARD` or `STRICT_PROTECTED` for sensitive/identity-hiding cases) and LLM calls execute outside database transactions and locks.
3. **Deterministic Policy Guardrails (`backend/app/ai/triage_policy.py`):**
   - Validates `category_id` against `grievance_category_master` and `department_id` against `department_directory`; missing or unapproved values fall back to authoritative Category Master defaults and force human review.
   - Cross-department routing recommendations differing from the Category Master default force mandatory human review.
   - Maps Phase 2/3 priorities (`CRITICAL` -> `P1`, `HIGH` -> `P2`, `MEDIUM`/`LOW` -> `P3`) and enforces a deterministic policy floor so AI suggestions or low confidence never downgrade priority below the Category Master / current grievance floor.
   - Configurable thresholds in `Settings`: `triage_low_confidence_threshold = 0.70` and `triage_high_risk_priorities = ["P1"]`.
   - Protected cases (`policy_sensitive`, `policy_identity_hiding`, `policy_requires_human_review`), `P1` priority, low confidence (`< 0.70`), uncertainty notes, and fallbacks all force `requires_human_review = True`.
   - Sets `ai_auto_rejected = False` and `ai_auto_closed = False` unconditionally.
   - Safe deterministic fallback (`build_triage_fallback`) activates on `AIGatewayError` (unavailable, timeout, rate limit, auth/config, invalid structured output), routing to authoritative defaults with `confidence = 0.0`, `fallback_used = True`, and mandatory human review.
4. **Admin-Only API Surface (`backend/app/api/v1/admin_grievances.py`):**
   - `POST /api/v1/admin/grievances/{grievance_id}/triage` (`201`) — runs lock-free AI triage, applies guardrails, and persists recommendation.
   - `GET /api/v1/admin/grievances/{grievance_id}/triage` (`200`) — lists persisted recommendations newest-first.
   - `POST /api/v1/admin/grievances/{grievance_id}/triage/{triage_id}/review` (`200`) — human Admin `ACCEPT`, `MODIFY` (validating target `department_id` against `department_directory`), or `REJECT`.
   - Enforces canonical lock order `users -> grievances` with locked `token_version` revalidation on writes, rejecting `CITIZEN`/`OFFICER` with `403`, and double-reviews or `CLOSED`/`REJECTED` grievances with `409`.
5. **PII-Safe Auditability (`backend/app/ai/triage_audit.py`):**
   - Registers strict `extra="forbid"` metadata schemas for `AI_TRIAGE_REQUESTED`, `AI_TRIAGE_GUARDRAIL_APPLIED`, `AI_TRIAGE_REVIEW_REQUIRED`, and `AI_TRIAGE_REVIEWED` alongside `AI_GATEWAY_EXECUTED` and `AI_ASSIGNMENT_RECOMMENDED` (using existing `PolicyRuleCode` literals).
   - Never stores raw complaint text, raw audio, emails, phones, API keys, unredacted PII, or full prompts in `audit_logs`.

## Security & Privacy Considerations

- `STRICT_PROTECTED` redaction applies automatically whenever `policy_sensitive` or `policy_identity_hiding` is true.
- Unredacted grievance text and personal identifiers are excluded from audit logs and summary strings.
- Authorization is enforced server-side (`ADMIN`-only); client-supplied priority, department, or review fields are validated against authoritative DB tables and policy floors.
- Note: Deterministic regex redaction does not guarantee complete PII removal for unstructured names across all languages; DB-level RBAC and identity-hiding projections remain the primary confidentiality boundary.

## Alternatives Considered

- **Mutating `grievances` columns directly with AI outputs:** Rejected because it violates the Phase 1–3 invariant that AI recommends while deterministic policy and human reviewers govern lifecycle mutations, and would weaken auditability of AI vs. policy vs. human decisions.
- **Creating a second AI client for triage:** Rejected to avoid duplicating model allowlists, retry logic, secret sanitization, and telemetry/audit accounting already provided by `LLMGateway`.
- **Adding RAG/embeddings (`pgvector`) inside triage:** Deferred because `pgvector` is not yet installed on PostgreSQL 18.7 / `backend/.venv` and keeping triage decoupled from RAG reduces blast radius.

## Consequences

- Full separation of AI proposal (`ai_*`), deterministic effective decision (`effective_*`), and human review decision (`review_*`) enables future evaluation of AI vs. human agreement.
- Downstream `admin_assign_grievance` and officer transition endpoints remain completely compatible after triage review updates `grievances.department_id` and `grievances.priority`.
- Requires applying migration `0007_phase43_triage_routing` and least-privilege `grs_app_runtime` grants (`SELECT, INSERT, UPDATE` on `grievance_triage_recommendations`) to PostgreSQL databases.

## Verification Limitations

- Offline backend suite passed (`161 passed, 15 skipped, 0 failed`) using `MockLLMProvider` and SQLite; frontend checks passed (`7/7` Vitest, build, lint).
- SQLite migration verification (`upgrade`/`downgrade`) does **not** prove PostgreSQL migration correctness.
- Live PostgreSQL integration tests (15 skipped in offline run) and live `GEMINI_API_KEY` API verification have **not** been executed for Phase 4.3.
- Not production-ready.
