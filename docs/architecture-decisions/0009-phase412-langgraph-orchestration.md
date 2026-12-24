# ADR 0009: Phase 4.12 LangGraph Agent Orchestration

- **Status:** Implemented (Offline-verified; PostgreSQL `grievance_test` migration `0015` pending live credentialed run)
- **Date:** 2026-12-25
- **Scope:** Controlled, human-gated LangGraph orchestration over existing Phase 4.3–4.11 AI & governance services

## 1. Context & Product Invariant

HackFusion 4.0 provides modular capabilities across triage (`triage_service`), duplicate detection (`duplicate_service`), hybrid RAG (`rag_service`), investigation context & grounded recommendations (`recommendation_service`), and multilingual citizen communications (`communication_service`).

Phase 4.12 introduces **LangGraph (`langgraph==1.3.6`, `langgraph-checkpoint-postgres==3.3.0`)** as an explicit, typed orchestration layer.

> **Critical Invariant:** **Workflow completion (`COMPLETED` / `COMPLETED_WITH_WARNINGS`) does NOT resolve, reject, reassign, or close a grievance.** AI coordinates advisory evidence and drafts; human decision gates are mandatory.

## 2. Workflow Architecture & Diagram

```mermaid
flowchart TD
    START([START]) --> INIT[initialize]
    INIT -->|valid| TRIAGE[triage]
    INIT -->|error| COMP[completion]
    TRIAGE --> DUP[duplicate_detection]
    DUP --> RAG[knowledge_retrieval]
    RAG --> INV[investigation_context]
    INV -->|sufficient| REC[recommendation]
    INV -->|insufficient| COMP
    REC --> RECGATE{recommendation_gate\nHITL Interrupt}
    RECGATE -->|APPROVED / PROCEED_WITH_WARNINGS| COMM[communication_draft]
    RECGATE -->|REJECTED| COMP
    COMM --> COMMGATE{communication_gate\nHITL Interrupt}
    COMMGATE --> COMP
    COMP --> END([END])
```

## 3. Node Responsibilities & Conditional Edges

1. **`initialize` (`initialize_node`):** Validates grievance existence and constructs a minimal, PII-free `grievance_context` (`grievance_id`, `category_id`, `department_id`, `status`, `priority`, `is_sensitive`, `language`, `broad_location_taluka`).
2. **`triage` (`triage_node`):** For `ADMIN` actors, invokes `run_grievance_triage`; for `OFFICER` actors, reads any existing `GrievanceTriageRecommendation` or records `TRIAGE_SKIPPED:ADMIN_ROLE_REQUIRED` without mutating assignments.
3. **`duplicate_detection` (`duplicate_detection_node`):** Calls deterministic `detect_duplicates_for_grievance` (advisory only; never auto-merges or rejects).
4. **`knowledge_retrieval` (`knowledge_retrieval_node`):** Calls RBAC-scoped `execute_rag_query`. Empty/insufficient results record `RAG_INSUFFICIENT_EVIDENCE` warning and continue safely without fabricating citations.
5. **`investigation_context` (`investigation_context_node`):** Calls `build_grievance_context` to summarize lifecycle events, authorized duplicate references, PII redaction count, and evidence gaps.
6. **`recommendation` (`recommendation_node`):** Calls `generate_resolution_recommendation` to persist a grounded advisory recommendation.
7. **`recommendation_gate` (`recommendation_gate_node`):** Calls `langgraph.types.interrupt(...)` unless the linked `ResolutionRecommendation` is already `APPROVED`/`REJECTED` in the database. On resume, **re-queries the database** (never trusting a blind boolean flag) and blocks with `409 Conflict` if not approved or explicitly resumed with warnings.
8. **`communication_draft` (`communication_draft_node`):** Calls `generate_communication_draft` in the requested language (`en`/`hi`/`mr`), remaining in `DRAFT` and `NOT_SENT`.
9. **`communication_gate` (`communication_gate_node`):** Calls `langgraph.types.interrupt(...)` until the `CitizenCommunication` is `APPROVED`/`SENT`/`REJECTED` (or resumed with warnings). Never sends automatically.
10. **`completion` (`completion_node`):** Marks terminal workflow status (`COMPLETED`, `COMPLETED_WITH_WARNINGS`, or `FAILED`) and records `grievance_resolved_by_workflow = False`.

## 4. State Contract (`OrchestrationState`)

Defined in `backend/app/agents/orchestration/state.py` (`TypedDict`):
- Identifiers & lifecycle: `workflow_run_id`, `grievance_id`, `initiated_by`, `language`, `current_stage`, `workflow_status`
- Minimal authorized context & stage summaries: `grievance_context`, `triage_result`, `duplicate_result`, `retrieval_result`, `investigation_context`, `recommendation_result`, `communication_draft_result`
- Gate & error tracking: `pending_human_approval`, `approval_decisions`, `completed_stages`, `warnings`, `failed_stage`, `retry_count`, `error_code`, `safe_error_message`, `timestamps`, `execution_metadata`
- **No secrets, credentials, raw citizen complaint text, or internal LLM prompts are stored in checkpoint state.**

## 5. Durable Checkpointing & Recovery

- **Migration `0015_phase412_workflows`** (23 chars <= 32-char PostgreSQL `alembic_version` limit) creates:
  - `workflow_runs`
  - `workflow_checkpoints`
  - `workflow_stage_events`
  with least-privilege grants for `grs_app_runtime` (`SELECT`, `INSERT`, `UPDATE` on `workflow_runs`; `SELECT`, `INSERT`, `UPDATE`, `DELETE` on `workflow_checkpoints`; `SELECT`, `INSERT` on `workflow_stage_events`).
- **`DatabaseCheckpointSaver` (`backend/app/agents/orchestration/checkpointer.py`):** Implements LangGraph `BaseCheckpointSaver` backed by `workflow_checkpoints` via SQLAlchemy, supporting durable pause/resume across process restarts on both SQLite and PostgreSQL without runtime DDL.

## 6. API Endpoints & Security Model

Registered under `/api/v1` (`backend/app/api/v1/workflows.py`):
- `POST /api/v1/grievances/{grievance_id}/workflow` (supports `Idempotency-Key`; returns `409` if an active run exists)
- `GET /api/v1/grievances/{grievance_id}/workflows`
- `GET /api/v1/workflows/{workflow_run_id}`
- `GET /api/v1/workflows/{workflow_run_id}/history`
- `POST /api/v1/workflows/{workflow_run_id}/resume` (reauthorizes user + verifies `WAITING_FOR_REVIEW` + verifies DB artifact approval)
- `POST /api/v1/workflows/{workflow_run_id}/cancel`

All endpoints enforce:
- `OFFICER` / `ADMIN` RBAC (`CITIZEN` receives `403`)
- Officer department scope (`user.department_id == grievance.department_id`)
- Sensitive-case clearance (`user.can_handle_sensitive` for `OFFICER`)
- Non-PII audit events (`WORKFLOW_ORCHESTRATION_STARTED`, `WORKFLOW_ORCHESTRATION_PAUSED`, `WORKFLOW_ORCHESTRATION_RESUMED`, `WORKFLOW_ORCHESTRATION_COMPLETED`, `WORKFLOW_ORCHESTRATION_FAILED`, `WORKFLOW_ORCHESTRATION_CANCELLED`, `WORKFLOW_ACCESS_DENIED`).

## 7. Error Handling & Bounded Retries

- Transient errors (`TimeoutError`, `RETRYABLE_AI_ERROR_CODES`, HTTP `5xx`) are retried up to `max_retries_per_stage = 1` in `_run_with_bounded_retry`.
- Authorization (`401`/`403`), not-found (`404`), conflict (`409`), and validation (`422`) errors are never retried.
- `record_business_failure_audit` is invoked after `db.commit()` on `FAILED` runs so internal `db.rollback()` never reverts the `FAILED` workflow status.

## 8. Testing Instructions & Known Limitations

- **Backend tests:** `.\.venv\Scripts\pytest.exe -q tests\test_phase412_workflows.py --tb=short`
- **Frontend tests:** `npm test && npm run lint && npm run build`
- **Known Limitations:**
  - Live Gemini calls were not executed (mocked via `MockLLMProvider`).
  - Live PostgreSQL `0015_phase412_workflows` migration and PG integration run require interactive `grs_migrator` / `grs_app_runtime` credentials.
