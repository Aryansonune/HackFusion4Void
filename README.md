# Intelligent Grievance Redressal System (HackFusion 4.0)

Agentic AI-powered Intelligent Grievance Redressal System built with React + TypeScript + Vite and FastAPI + PostgreSQL (with `pgvector`, LangGraph, and Langfuse planned for Phase 4.3+ / 4.10+).

## Current Status: Phase 4.6 Implemented (Uncommitted) — Stage 6 Verdict: PASS WITH LIMITATIONS

- **Phases 1–3 (Committed through `6f6e676`):** Project foundation, synthetic datasets (`20` departments, `30` categories, `800` historical cases) & deterministic `category_policy.py`, Argon2id + HS256 JWT RBAC, role-projected catalog APIs, citizen grievance submission & idempotency, officer assignments & lifecycle state machine, and append-only `audit_logs` (`0001`–`0005`).
- **Phase 4.1 & 4.2 + Findings A–C (Committed at `94d27d7`):** AI Core (`LLMGateway`, `GeminiLLMProvider`, `MockLLMProvider`, fail-closed model allowlist, bounded transient retries, EN/HI/MR PII redaction, prompt injection delimiters, `AI_GATEWAY_EXECUTED` audit bridge), multilingual text & voice intake (`0006_phase4_intake_drafts`, 10 languages + `mixed`/`uncertain` with explicit `UNSUPPORTED` ASR honesty guard for Bhojpuri `bho`, zero audio persistence, React Citizen Intake UI), atomic confirmation transaction (**Finding A**), frontend save-before-confirm & `useRef` double-click guard (**Finding B**), and `CategoryOption` alignment (**Finding C**).
- **Phase 4.3 — Intelligent Triage & Department Routing (Committed at `d52d3dd`):**
  - Migration `0007_phase43_triage_routing` adds `grievance_triage_recommendations` without altering `0003` grievance immutability triggers.
  - Lock-free AI classification (`triage.classify_and_route@v1` via shared `LLMGateway` + `TriageModelOutput`) paired with separate deterministic policy guardrails (`backend/app/ai/triage_policy.py`) enforcing taxonomy allowlists, `P1`/`P2`/`P3` priority floor, mandatory human review, no auto-rejection/auto-closure, and safe deterministic fallback on AI failure.
- **Phase 4.4 — Knowledge Base & Keyword/Lexical RAG (Committed at `5455c0b`; True Hybrid RAG Pending `pgvector`):**
  - Migration `0008_phase44_knowledge_rag` adds `knowledge_documents` and `knowledge_chunks`. Honest `pgvector` detection reports `KEYWORD_ONLY_PGVECTOR_UNAVAILABLE` because `pgvector` is absent locally; deterministic `reciprocal_rank_fusion()` is implemented and unit-tested.
- **Phase 4.5 — Deterministic Duplicate Grievance Detection & Grouping (Committed at `1e42048`):**
  - Migration `0009_phase45_duplicate_detection` adds `duplicate_groups` and `duplicate_group_members` (`FK RESTRICT`, `UNIQUE (group_id, grievance_id)`) without modifying `grievances`.
  - Weighted deterministic scorer (`category=0.25`, `department=0.20`, `location=0.20`, `keywords=0.25`, `time_proximity=0.10`), PII-like token filtering in `matching_reasons`, all-member RBAC/clearance enforcement, `existing_group_id` non-leakage, lock-safe denial auditing, and `PROTECTED` retention.
- **Phase 4.6 — SLA Intelligence, Mock Escalation, Dispute Lifecycle, Optional Langfuse & Operational UI (Implemented, Uncommitted):**
  - Migration `0010_phase46_sla_escalations` adds `sla_escalations` with `CHECK is_mock_dispatch IS TRUE` and partial unique index `uq_sla_escalations_one_active` on `(grievance_id, action_type) WHERE status = 'ACTIVE'`.
  - Pure deterministic SLA engine (`backend/app/ai/sla_engine.py`: `BREACHED` `> 1.00`, `HIGH_BREACH_RISK` `0.90–1.00`, `AT_RISK` `0.70–<0.90`, `NORMAL` `< 0.70`, immutable `sla_due_at` snapshot precedence, timezone-aware UTC).
  - Routes: `GET /api/v1/sla/alerts` (`OFFICER`, `ADMIN`) and `POST /api/v1/grievances/{grievance_id}/escalate` (`OFFICER`, `ADMIN`, mock-only via `DepartmentDirectory.mock_webhook_id`, `409` on duplicate/inactive, `PROTECTED` audit retention, lock-safe denial auditing).
  - Reuses existing Phase 3 dispute/adjudication endpoints (`POST /api/v1/grievances/{id}/dispute`, `POST /api/v1/admin/grievances/{id}/adjudicate`) and atomically resolves active SLA escalations on `RESOLVED`/`CLOSED`/`REJECTED` transitions without deleting history or auto-escalating on reopen.
  - Optional failure-isolated Langfuse sink (`backend/app/ai/observability.py`, `LANGFUSE_ENABLED=false` default, lazy optional SDK, closed metadata allowlist, complete suppression for sensitive/identity-hiding cases).
  - Role-based React Officer/Admin workspace (`frontend/src/components/OperationsWorkspace.tsx`) with SLA alerts, explicit mock escalation confirmation, read-only Officer disputes, Admin adjudication confirmation, and on-demand history panel (Citizen `IntakeWorkspace` preserved unchanged).

### Verification Boundaries & Known Limitations

- **Latest Verified Offline & Live Database Results (M2 / M3 / M4):**
  - **M2 Live PostgreSQL 18.7 (`127.0.0.1:55432/grievance_test` @ `0010_phase46_sla_escalations`):** **`15 passed in 20.25s`** with separate non-superuser `grs_migrator` & `grs_app_runtime` roles (`ACTIVE_ADVISORY_LOCKS=0`, all `13` operational tables empty post-test, catalog `20/30/800` preserved); safety guards **`31 passed in 0.49s`**.
  - **Backend offline suite (Stage 6 baseline):** **`187 passed, 15 skipped, 0 failed`** (`235.79s`); **M3/M4 AI & Phase 4 focused batch:** **`72 passed in 75.13s`**.
  - **Frontend:** Vitest **`12 passed (12)`** (`2` test files: `5` `OperationsWorkspace` + `7` `IntakeWorkspace`), `tsc -b && vite build` passed (`550ms`), `oxlint` **`0 warnings and 0 errors`**.
  - **API health check:** `GET /health` → **`200 OK`**.
  - **Alembic head:** **`0010_phase46_sla_escalations (head)`** (`17` public tables).
- **Explicitly Unverified / Blocked:**
  - Live `GEMINI_API_KEY` LLM/ASR/RAG calls (root `.env` contains placeholder only).
  - `pgvector` semantic retrieval (`pg_available_extensions` returned `[]` on PG 18.7; absent from `backend/.venv`).
  - Live Langfuse deployment / SDK integration (`langfuse` absent from `backend/.venv`).
  - Browser E2E tests (e.g., Playwright) and production deployment readiness.
- **Phase 4.9–4.11 — Grounded Resolution Recommendations, Officer Review UI & Citizen Communication Intelligence (Committed at `c5e76ee`):**
  - Migration `0013_phase49_recommendations` adds `resolution_recommendations`; migration `0014_phase411_communications` adds `citizen_communications` (`DRAFT → PENDING_REVIEW → APPROVED / REJECTED / NEEDS_REVISION → QUEUED → SENT / FAILED`).
  - Multilingual citizen updates in English (`en`), Hindi (`hi`), and Marathi (`mr`) grounded in verified case facts only, with deterministic fallback templates, `MockCommunicationDeliveryProvider` (`MOCK_DELIVERED`), and strict citizen-ownership filtering (`GET /api/v1/citizen/grievances/{grievance_id}/communications`).
- **Phase 4.12 — LangGraph Agent Orchestration (Committed at `cc3a023`):**
  - Integrates `langgraph==1.3.6` and `langgraph-checkpoint-postgres==3.3.0` (`backend/app/agents/orchestration/`) coordinating triage, duplicate detection, RAG, investigation context, grounded recommendations, and citizen communication drafting with mandatory HITL `interrupt()` gates (`RECOMMENDATION_REVIEW`, `COMMUNICATION_APPROVAL`).
  - Migration `0015_phase412_workflows` adds `workflow_runs`, `workflow_checkpoints`, and `workflow_stage_events` with `DatabaseCheckpointSaver` durable persistence and least-privilege `grs_app_runtime` grants.
  - Workflow completion (`COMPLETED` / `COMPLETED_WITH_WARNINGS`) never resolves, rejects, or closes a grievance. See [ADR 0009](docs/architecture-decisions/0009-phase412-langgraph-orchestration.md).
  - Phase 4.12 verification: SQLite multi-process checkpoint resume **tested** (`5/5`); live PostgreSQL migration `0015`, PostgreSQL durable checkpoint validation, and live Gemini calls remain **pending**.
- **Phase 4.13 — Controlled Workflow Automation (Committed at `7aab14a`):**
  - Deterministic rule engine (`backend/app/agents/automation/rules.py`) and bounded approval-gated action registry (`automation_tasks`, `automation_action_proposals`, `automation_execution_events` in migration `0016_phase413_automation`).
  - Reuses Phase 4.6 `calculate_sla_status()` for SLA breach/at-risk rules, enforces RBAC/department/sensitive-case isolation and execution-time reauthorization, and prohibits autonomous grievance rejection, closure, or message dispatch.
- **Phase 4.14 — AI Evaluation & Observability (Implemented, Pending Commit):**
  - Deterministic + bounded-live evaluation harness (`backend/app/ai/evals/harness.py`), versioned 15-case synthetic dataset (`DATASET_VERSION="4.14.0-synthetic-v1"` in `backend/app/ai/evals/dataset.py` covering EN/HI/MR, expired SOP exclusion, unauthorized department/sensitive exclusion, prompt-injection resilience, invalid structured output fallback, and insufficient evidence), and explicit quality metrics (`backend/app/ai/evals/metrics.py`).
  - File-backed versioned run persistence under `data/evaluations/` (no DB schema migration beyond `0016_phase413_automation`), compatible run comparison & regression detection, JSON/Markdown export, and privacy-safe `AITelemetryTracker` + `LangfuseTelemetrySink` (`langfuse_enabled=False` / `langfuse_configured=False` by default).
  - RBAC-enforced APIs (`/api/v1/evaluations/runs*`, `/api/v1/observability/summary`; `OFFICER` + `ADMIN`, with `mode="gemini"` restricted to `ADMIN` and capped at `MAX_LIVE_GEMINI_EVAL_CASES=3`) and React `EvaluationObservabilityTab` inside `OperationsWorkspace`.
  - Latest Phase 4.14 verification: backend focused + regression batch **`64 passed in 136.43s`** (`test_phase414_evaluations.py` `6/6` + `4.13`/`4.12`/`4.11`/`4.9`/audit/AI foundation); frontend Vitest **`7 files, 29 passed`**, `oxlint` **`0 warnings, 0 errors`**, `tsc -b && vite build` passed (`382ms`); bounded live Gemini smoke (`mode="gemini"`, `max_cases=1`, `EVAL-01`, `gemini-2.5-flash`) executed cleanly (`schema_valid=True`, `citation_valid=True`, `latency_ms=3143`, caught `insufficient_evidence=True != expected False`). Live Langfuse server and dual-role `test_postgres_integration.py` remain **pending**.
- **Scope Note:** No production readiness is claimed. All notifications, SMS/WhatsApp/email dispatches, and escalation webhooks are simulated only (`MockCommunicationDeliveryProvider` / `COMMUNICATION_DELIVERY_PROVIDER=mock`).

## Prerequisites (Verified)

- Python `3.12.3`
- Node `v24.13.1` / npm `11.8.0`
- Git `2.53.0`

## Reproducible Setup (Windows PowerShell)

### 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Run backend tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Run the backend server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Verify health endpoint: `GET http://localhost:8000/health`

### 2. Frontend

```powershell
cd frontend
npm ci
npm test -- --run
npm run build
npm run lint
npm run dev
```

### 3. Database Setup & Dataset Ingestion (Phase 2)

> **Synthetic Data Notice:** The CSV files in `data/synthetic/` are synthetic demonstration datasets only (`is_real_contact=False`, `data_origin=SYNTHETIC_DEMO`). `mock_grievance_history.csv` is the original supplied CSV; `department_directory.csv` and `grievance_category_master.csv` are reconstructed CSVs matching the exact records provided in the project conversation. Never contact placeholder `.invalid` emails or mock webhook IDs.

1. Copy `.env.example` to `.env` at the repository root and set `DATABASE_URL` to your PostgreSQL / Supabase connection string (using `postgresql+psycopg://...`):

```powershell
Copy-Item .env.example .env
# Edit .env and set DATABASE_URL=postgresql+psycopg://...
```

2. Run Alembic database migrations from `backend/`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

3. Validate and idempotently ingest the synthetic datasets (safe to re-run without creating duplicates):

```powershell
.\.venv\Scripts\python.exe -m app.ingestion.cli
```

Optional overrides: `--dataset-dir <path>` and `--database-url <url>`.

## Documentation

- [Security & Privacy Architecture](docs/security-and-privacy.md)
- [Evaluation Plan](docs/evaluation-plan.md)
- [ADR 0001: Foundation Stack](docs/architecture-decisions/0001-foundation-and-stack.md)
- [ADR 0002: Phase 2 Database & Dataset Foundation](docs/architecture-decisions/0002-phase2-database-and-dataset-foundation.md)
- [ADR 0003: Phase 4.1 AI Core & Contracts](docs/architecture-decisions/0003-phase4-ai-core-and-contracts.md)
- [ADR 0004: Phase 4.2 Multilingual & Voice Intake](docs/architecture-decisions/0004-phase4-multilingual-voice-intake.md)
- [ADR 0005: Phase 4.3 Intelligent Triage & Department Routing](docs/architecture-decisions/0005-phase4-intelligent-triage-and-routing.md)
- [ADR 0006: Phase 4.4 Knowledge Base & Keyword/Lexical RAG (Hybrid Pending `pgvector`)](docs/architecture-decisions/0006-phase4-knowledge-base-and-rag.md)
- [ADR 0007: Phase 4.5 Deterministic Duplicate Grievance Detection & Grouping](docs/architecture-decisions/0007-phase4-duplicate-detection.md)
- [ADR 0008: Phase 4.6 SLA Intelligence, Mock Escalation, Observability & Operational UI](docs/architecture-decisions/0008-phase4-sla-escalation-observability-and-ui.md)
- [Project Journey Audit (Phases 1–4.2)](docs/audits/PROJECT_JOURNEY_AUDIT_PHASE_1_TO_4_2.md)
