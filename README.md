# Intelligent Grievance Redressal System (HackFusion 4.0)

Agentic AI-powered Intelligent Grievance Redressal System built with React + TypeScript + Vite and FastAPI + PostgreSQL (with `pgvector`, LangGraph, and Langfuse planned for Phase 4.3+ / 4.10+).

## Current Status: Phase 4.4 Implemented (Uncommitted) — Pending PG, `pgvector` & Live AI Verification

- **Phases 1–3 (Committed through `6f6e676`):** Project foundation, synthetic datasets (`20` departments, `30` categories, `800` historical cases) & deterministic `category_policy.py`, Argon2id + HS256 JWT RBAC, role-projected catalog APIs, citizen grievance submission & idempotency, officer assignments & lifecycle state machine, and append-only `audit_logs` (`0001`–`0005`).
- **Phase 4.1 & 4.2 + Findings A–C (Committed at `94d27d7`):** AI Core (`LLMGateway`, `GeminiLLMProvider`, `MockLLMProvider`, fail-closed model allowlist, bounded transient retries, EN/HI/MR PII redaction, prompt injection delimiters, `AI_GATEWAY_EXECUTED` audit bridge), multilingual text & voice intake (`0006_phase4_intake_drafts`, 10 languages + `mixed`/`uncertain` with explicit `UNSUPPORTED` ASR honesty guard for Bhojpuri `bho`, zero audio persistence, React Citizen Intake UI), atomic confirmation transaction (**Finding A**), frontend save-before-confirm & `useRef` double-click guard (**Finding B**), and `CategoryOption` alignment (**Finding C**).
- **Phase 4.3 — Intelligent Triage & Department Routing (Committed at `d52d3dd`):**
  - Migration `0007_phase43_triage_routing` adds `grievance_triage_recommendations` without altering `0003` grievance immutability triggers.
  - Lock-free AI classification (`triage.classify_and_route@v1` via shared `LLMGateway` + `TriageModelOutput`) paired with separate deterministic policy guardrails (`backend/app/ai/triage_policy.py`) enforcing taxonomy allowlists, `P1`/`P2`/`P3` priority floor (never lowered for low confidence), configurable thresholds (`triage_low_confidence_threshold = 0.70`, `triage_high_risk_priorities = ["P1"]`), mandatory human review for protected/uncertain/low-confidence/`P1`/fallback cases, no auto-rejection/auto-closure, and safe deterministic fallback on AI failure.
  - Admin-only endpoints under `/api/v1/admin/grievances/{grievance_id}/triage` (`POST`, `GET`, and `POST /{triage_id}/review` for `ACCEPT`/`MODIFY`/`REJECT`; `ACCEPT` rejects override fields with `422`) with `users -> grievances` lock order, `token_version` revalidation, and PII-safe audit events (`AI_TRIAGE_REQUESTED`, `AI_TRIAGE_GUARDRAIL_APPLIED`, `AI_TRIAGE_REVIEW_REQUIRED`, `AI_TRIAGE_REVIEWED`, `AI_GATEWAY_EXECUTED`, `AI_ASSIGNMENT_RECOMMENDED`).
- **Phase 4.4 — Knowledge Base & Keyword/Lexical RAG (Implemented, Uncommitted; True Hybrid RAG Pending `pgvector`):**
  - Migration `0008_phase44_knowledge_rag` adds `knowledge_documents` and `knowledge_chunks` with version uniqueness, SHA-256 checks, `source_origin`, `access_scope`, `status`, and `embedding_status` constraints.
  - Honest `pgvector` detection reports `KEYWORD_ONLY_PGVECTOR_UNAVAILABLE` (`semantic_retrieval_available=False`, `embedding_status="PENDING_PGVECTOR"`) because `pgvector` is absent from both `backend/.venv` and PostgreSQL 18.7; deterministic `reciprocal_rank_fusion()` is implemented and unit-tested for future hybrid fusion.
  - Six routes under `/api/v1`: Admin KB ingestion/listing/version history/diagnostics (`/admin/knowledge/*`) and Officer/Admin RBAC-scoped search & grounded RAG Q&A (`/knowledge/search`, `/knowledge/rag-query`) with cross-dept `403`, strict citation validation (stripping fabricated IDs), low-evidence refusal, conflict detection, and PII-safe audits (`AI_KB_DOCUMENT_INGESTED`, `AI_RAG_CITATION_VALIDATION_FAILED`, `AI_RAG_ACCESS_DENIED`).
- **Duplicate Detection / LangGraph / SLA Prediction (Phase 4.5+):** **Planned / Not Started.**

### Verification Boundaries & Known Limitations

- **Latest Reported Offline Verification (Phase 4.4):** Backend SQLite suite (`167 passed, 15 skipped, 0 failed` in `234.05s`; `15` opt-in PG tests skipped); focused RAG tests (`6 passed in 12.55s`); Alembic head `0008_phase44_knowledge_rag`; Frontend Vitest (`7 passed`), `tsc -b && vite build` (`516ms`, `0` errors), and `oxlint` (`0` warnings/errors).
- **Previously Reported Live PostgreSQL Verification (Pre-4.3 baseline on `grievance_test`):** `15 passed, 0 failed` (`13.80s`) prior to migrations `0007` and `0008`. **PostgreSQL integration tests and migrations `0007`/`0008` on PostgreSQL remain pending.**
- **Not Verified:** Live `GEMINI_API_KEY` LLM/ASR/RAG calls, `pgvector` semantic retrieval (not installed locally), real-world noisy rural audio / multi-language ASR quality, browser-based E2E tests (e.g., Playwright), PostgreSQL verification of `0007`/`0008`, and production deployment readiness.
- **Scope Note:** No production readiness is claimed. Frontend currently covers Citizen authentication and conversational intake drafts; Citizen tracking/dispute views and Officer/Admin web dashboards (including triage review and KB/RAG UI) are API-only. Notifications are simulated only.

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
- [Project Journey Audit (Phases 1–4.2)](docs/audits/PROJECT_JOURNEY_AUDIT_PHASE_1_TO_4_2.md)
