# ADR 0007: Phase 4 Section 4.5 Deterministic Duplicate Grievance Detection & Grouping

- **Status:** Accepted (Phase 4, Section 4.5 — Uncommitted)
- **Date:** 2026-12-23

## Context & Problem

Multiple citizens frequently submit separate grievances describing the same civic incident (for example, a main drinking water pipeline rupture or an exposed live wire). Without duplicate detection, officers may spend redundant effort inspecting the same incident independently.

However, automatically merging, rejecting, closing, or resolving grievances would violate core Phase 1–3 governance guarantees and could discard citizen evidence or suppress protected complaints. Additionally, `pgvector` is not installed locally, so Phase 4.5 must operate deterministically with zero external dependencies.

## Decision

1. **Non-Destructive Grouping Schema (`0009_phase45_duplicate_detection`):**
   - Added `duplicate_groups` and `duplicate_group_members` (`FK RESTRICT` to `grievances`, `department_directory`, `grievance_category_master`, and `users`).
   - Enforces `UNIQUE (group_id, grievance_id)`, `member_role IN ('PRIMARY', 'DUPLICATE')`, `status IN ('OPEN', 'CLOSED')`, and `similarity_score IS NULL OR (similarity_score >= 0.0 AND similarity_score <= 1.0)`.
   - Zero alterations to `grievances` or Phase 3 `0003_phase3_grievances` immutability triggers. Original grievance records remain 100% intact.

2. **Deterministic Explainable Similarity Engine (`backend/app/ai/duplicate_detection.py`):**
   - Weighted additive formula summing to `1.00`:
     - Category exact match: `0.25`
     - Department exact match: `0.20`
     - Location/taluka match: `0.20` (`1.0` for matching taluka + locality, `0.70` for taluka only)
     - Normalized keyword overlap (Jaccard over Unicode-NFC, stopword-filtered English + Devanagari tokens): `0.25`
     - Time proximity within configurable window: `0.10` (linear decay inside `duplicate_time_window_days`)
   - Configurable settings in `Settings`: `duplicate_similarity_threshold = 0.45`, `duplicate_high_confidence_threshold = 0.75`, `duplicate_time_window_days = 30`, `duplicate_max_candidates = 10`.
   - Deterministic tie-breaking: `(-similarity_score, -time_proximity_score, grievance_id)`.
   - Missing fields are handled safely (`0.0` contribution); matches are never fabricated.

3. **Human-Approved Grouping & RBAC (`backend/app/services/duplicate_service.py`, `backend/app/api/v1/duplicates.py`):**
   - `POST /api/v1/grievances/{grievance_id}/duplicates/detect` (`OFFICER`, `ADMIN`) — advisory only (`advisory_only=True`, `auto_action_taken=False`).
   - `POST /api/v1/duplicate-groups` (`OFFICER`, `ADMIN`, `201`) — human creates a group with primary + duplicate(s); rejects self-grouping (`422`).
   - `GET /api/v1/duplicate-groups` (`OFFICER`, `ADMIN`) — paginated listing scoped by role & department.
   - `GET /api/v1/duplicate-groups/{group_id}` (`OFFICER`, `ADMIN`) — group detail & member links.
   - `POST /api/v1/duplicate-groups/{group_id}/members` (`OFFICER`, `ADMIN`, `201`) — manually links a grievance into an `OPEN` group; server recomputes similarity score & reasons.
   - Officers are restricted strictly to their own department and require `can_handle_sensitive=True` for protected (`policy_sensitive` / `policy_identity_hiding`) grievances; unauthorized access fails closed with `403` and logs `DUPLICATE_ACCESS_DENIED`.

4. **PII-Safe Auditability (`backend/app/ai/duplicate_audit.py`):**
   - Registers strict `extra="forbid"` metadata schemas: `DUPLICATE_DETECTION_RUN`, `DUPLICATE_GROUP_CREATED`, `DUPLICATE_GRIEVANCE_LINKED`, and `DUPLICATE_ACCESS_DENIED`.
   - Summaries and metadata never contain citizen IDs, complaint text, emails, or phone numbers.
   - Candidate API responses omit `citizen_user_id` and `complaint_text`.

## Alternatives Considered

- **Semantic vector matching with `pgvector`:** Deferred because `pgvector` is not available locally and deterministic scoring is transparent, auditable, and reproducible.
- **Auto-closing or auto-merging high-scoring duplicates:** Rejected because it violates human-in-the-loop governance and risks discarding distinct citizen reports or evidence.
- **Creating a new React dashboard in this phase:** Deferred because the current frontend contains only Citizen auth/intake; adding an Officer/Admin dashboard belongs to a dedicated UI phase.

## Consequences & Limitations

- Zero new external services or dependencies required.
- Lexical Jaccard keyword overlap may miss paraphrases or cross-language duplicates (e.g., Marathi vs. English descriptions of the same incident); future `pgvector` multilingual embeddings can augment this as a separate phase.
- Duplicate grouping is API-only pending Officer/Admin UI implementation.
- Live PostgreSQL migration `0009`, `grs_app_runtime` grants on `duplicate_groups`/`duplicate_group_members`, and the 15-test live PG suite remain pending.
