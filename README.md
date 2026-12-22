# Intelligent Grievance Redressal System (HackFusion 4.0)

Agentic AI-powered Intelligent Grievance Redressal System built with React + TypeScript + Vite and FastAPI + PostgreSQL (with `pgvector`, LangGraph, and Langfuse planned for Phase 4.3+ / 4.10+).

## Current Status: Phase 4.2 Implemented (Uncommitted) — Pre-Phase 4.3 Gate

- **Phases 1–3 (Committed through `6f6e676`):** Project foundation, synthetic datasets (`20` departments, `30` categories, `800` historical cases) & deterministic `category_policy.py`, Argon2id + HS256 JWT RBAC, role-projected catalog APIs, citizen grievance submission & idempotency, officer assignments & lifecycle state machine, and append-only `audit_logs` (`0001`–`0005`).
- **Phase 4.1 — AI Core, Contracts & Foundation (Implemented, Uncommitted):** Provider-independent `LLMGateway`, `GeminiLLMProvider` (`google-genai==3.9.0`) & `MockLLMProvider`, fail-closed model allowlist (`AI_APPROVED_MODELS`), bounded retries on transient errors, strict frozen Pydantic v2 contracts, policy-aware EN/HI/MR PII redaction (`STANDARD` / `STRICT_PROTECTED`), prompt injection delimiters, secret-stripped error normalization, and `AI_GATEWAY_EXECUTED` audit bridge.
- **Phase 4.2 — Multilingual & Voice Conversational Intake (Implemented, Uncommitted):** Migration `0006_phase4_intake_drafts` (`intake_drafts`, `intake_turns`, 11-language `grievances` check), `SpeechGateway` (`GeminiSpeechProvider` + `MockSpeechProvider`) with magic-byte validation, WAV duration parsing, private temp-file cleanup, zero audio persistence, and 10-language support (`mr`, `hi`, `en`, `kn`, `te`, `bho`, `gu`, `bn`, `ta`, `fr` plus `mixed`/`uncertain` — with explicit `UNSUPPORTED` ASR honesty guard for Bhojpuri `bho`), plus React Citizen Intake UI (`AuthPanel.tsx`, `IntakeWorkspace.tsx`).
- **Findings A, B, and C (Implemented & Verified, Uncommitted):**
  - **Finding A:** Atomic single-transaction draft confirmation (`confirm_and_submit_intake_draft()` + `stage_grievance_submission_in_tx()`) under `SELECT ... FOR UPDATE`.
  - **Finding B:** Dirty-state detection across 9 fields, auto-`PATCH` before confirmation with failure preservation, canonical post-confirm UI sync, and synchronous `useRef` double-click guard.
  - **Finding C:** Frontend `CategoryOption` aligned to backend `CategoryCitizenResponse` (`responsible_department`, `default_priority`).
- **Phase 4.3 (Knowledge Base & Hybrid RAG) and Phases 4.4–4.12:** **Planned / Not Started.** Phase 4.3 is blocked on installing the `pgvector` server extension on PostgreSQL 18.7 and adding `pgvector` to `backend/.venv` / `requirements.txt`.

### Verification Boundaries & Known Limitations

- **Previously Reported Offline Verification:** Backend SQLite suite (`153 passed, 15 skipped, 0 failed` across `168` collected tests; `15` PG tests skipped when PG env vars are unset); Frontend Vitest (`7 passed`), `tsc -b && vite build` (`0` errors), and `oxlint` (`0` warnings/errors).
- **Previously Reported Live PostgreSQL Verification (User-Executed on isolated `grievance_test`):** `15 passed, 0 failed` (`13.80s`), including `test_pg_phase42_concurrent_intake_confirmation_atomic`.
- **Not Verified:** Live `GEMINI_API_KEY` LLM/ASR calls, real-world noisy rural audio / multi-language ASR quality, browser-based E2E tests (e.g., Playwright), and production deployment readiness.
- **Scope Note:** Frontend currently covers Citizen authentication and conversational intake drafts; Citizen tracking/dispute views and Officer/Admin web dashboards are API-only. Notifications are simulated only.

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
- [Project Journey Audit (Phases 1–4.2)](docs/audits/PROJECT_JOURNEY_AUDIT_PHASE_1_TO_4_2.md)
