# Intelligent Grievance Redressal System (HackFusion 4.0)

Agentic AI-powered Intelligent Grievance Redressal System built with React + TypeScript + Vite, FastAPI, PostgreSQL + pgvector, LangGraph, and Langfuse.

## Current Status: Phase 1 (Foundation Skeleton)

Phase 1 provides only:
- Project directory & documentation baseline (`docs/`)
- Minimal FastAPI service with a `GET /health` endpoint and `pytest` verification (`backend/`)
- React + TypeScript + Vite frontend skeleton (`frontend/`)

No database schemas, authentication, LLM agents, or domain logic are implemented yet.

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
npm run build
npm run dev
```

## Documentation

- [Security & Privacy Architecture](docs/security-and-privacy.md)
- [Evaluation Plan](docs/evaluation-plan.md)
- `docs/architecture-decisions/` — Architecture Decision Records (ADRs)
