# ADR 0006: Phase 4 Section 4.4 Knowledge Base & Keyword/Lexical RAG (Hybrid Pending `pgvector`)

- **Status:** Accepted (Phase 4, Section 4.4 — Uncommitted)
- **Date:** 2026-12-23

## Context & Problem

After Phase 4.3 (`d52d3dd`, Intelligent Triage & Department Routing), the system needed an auditable, RBAC-scoped Knowledge Base and evidence-grounded RAG capability so authorized Officers and Admins can query policy documents, SOPs, and synthetic demonstration guidance without hallucinated citations or cross-department data leakage.

A critical environment constraint was verified before implementation:
- `pgvector` is **not** installed in `backend/.venv` (`WARNING: Package(s) not found: pgvector`).
- PostgreSQL 18.7 (`C:\Program Files\PostgreSQL\18\share\extension` and `lib`) contains **0** `*vector*` files (`VECTOR_FILE_COUNT=0`).

Therefore, Phase 4.4 must be strictly honest about retrieval capabilities—never faking semantic/vector search when `pgvector` is absent—while keeping the architecture ready for true hybrid keyword + vector retrieval via Reciprocal Rank Fusion (RRF) once `pgvector` is installed.

## Decision

1. **Versioned Knowledge Schema (`0008_phase44_knowledge_rag`):**
   - Added `knowledge_documents` and `knowledge_chunks` with `FK RESTRICT` references to `department_directory`, `grievance_category_master`, and `users`.
   - Enforces `UNIQUE (source_key, version)` on documents, `UNIQUE (document_id, chunk_index)` on chunks, SHA-256 length checks (`length(content_sha256) = 64`), and explicit allowlist `CHECK` constraints for:
     - `source_origin`: `SYNTHETIC_DEMO`, `OFFICIAL_POLICY`, `INTERNAL_SOP`
     - `access_scope`: `PUBLIC_CITIZEN`, `OFFICER_ALL`, `OFFICER_DEPARTMENT`, `ADMIN_ONLY`
     - `status`: `ACTIVE`, `SUPERSEDED`, `ARCHIVED`
     - `embedding_status`: `PENDING_PGVECTOR`, `NOT_CONFIGURED`, `INDEXED`
   - Keeps Phase 3 `0003_phase3_grievances` immutability triggers untouched.
   - `data/synthetic/knowledge_docs/README.md` marks all demo KB material explicitly as `SYNTHETIC_DEMO`.

2. **Idempotent Ingestion, Versioning & Superseding (`backend/app/ai/rag_ingestion.py`, `backend/app/services/rag_service.py`):**
   - Validates and normalizes text, caps document payloads at `200_000` bytes, computes SHA-256 content hashes, splits text into overlapping chunks, and derives deterministic `chunk_id` values.
   - Re-ingesting identical `(source_key, content_sha256)` is an idempotent skip (`idempotent_skip=True`); ingesting updated content increments `version` and automatically marks prior `ACTIVE` versions as `SUPERSEDED`.

3. **Honest Retrieval & RRF Fusion Helper (`backend/app/ai/rag_retrieval.py`):**
   - `detect_pgvector_status()` inspects actual runtime availability and honestly reports `retrieval_mode = "KEYWORD_ONLY_PGVECTOR_UNAVAILABLE"` and `semantic_retrieval_available = False` with `embedding_status = "PENDING_PGVECTOR"`.
   - Implements PostgreSQL full-text search (`to_tsvector` / `ts_rank_cd`) with a deterministic SQLite lexical fallback for offline tests, strictly scoped by caller RBAC role and department.
   - Provides a deterministic, unit-tested `reciprocal_rank_fusion()` helper ready to merge lexical and `pgvector` semantic rankings once `pgvector` is installed.
   - Includes lightweight conflict detection across retrieved active chunks.

4. **Evidence-Grounded RAG Agent & Strict Citation Validation (`backend/app/ai/rag_contracts.py`, `prompts/rag.py`, `services/rag_service.py`):**
   - Executes lock-free via the shared `LLMGateway` using prompt `rag.grounded_policy_answer@v1` (`RAG_GROUNDED_ANSWER_V1`).
   - Validates every citation ID returned by the model against the exact set of retrieved chunk IDs; fabricated/unverified IDs are stripped and audited via `AI_RAG_CITATION_VALIDATION_FAILED`.
   - Refuses to speculate when evidence is insufficient (low-evidence refusal) and surfaces conflicting chunk notices.
   - Never mutates grievance status, assignments, or lifecycle decisions.

5. **RBAC-Scoped API Surface (`backend/app/api/v1/knowledge.py`):**
   - `POST /api/v1/admin/knowledge/documents` (`ADMIN`) — create/idempotently ingest versioned KB documents.
   - `GET /api/v1/admin/knowledge/documents` (`ADMIN`) — list documents and versions.
   - `GET /api/v1/admin/knowledge/documents/{source_key}/versions` (`ADMIN`) — inspect version history.
   - `GET /api/v1/admin/knowledge/diagnostics` (`ADMIN`) — inspect honest `pgvector` status and indexing counts.
   - `POST /api/v1/knowledge/search` (`OFFICER`, `ADMIN`) — RBAC-scoped keyword/hybrid search (cross-department requests return `403`).
   - `POST /api/v1/knowledge/rag-query` (`OFFICER`, `ADMIN`) — evidence-grounded RAG policy Q&A with strict citation verification.

6. **PII-Safe Auditability (`backend/app/ai/rag_audit.py`):**
   - Registers strict `extra="forbid"` audit schemas `AI_KB_DOCUMENT_INGESTED`, `AI_RAG_CITATION_VALIDATION_FAILED`, and `AI_RAG_ACCESS_DENIED` with deterministic summary builders.
   - Raw document contents, citizen complaints, prompts, emails, phones, and credentials are never stored in `audit_logs`.

## Alternatives Considered

- **Mocking/simulating vector embeddings without `pgvector`:** Rejected because it would misrepresent keyword retrieval as semantic search and violate honesty/evaluation standards.
- **Allowing Officers to search across arbitrary departments:** Rejected to preserve strict least-privilege RBAC isolation; cross-department requests return `403` and emit `AI_RAG_ACCESS_DENIED`.
- **Trusting LLM-returned citation strings without verification:** Rejected to prevent hallucinated policy citations from reaching officers or admins.

## Consequences

- Clean upgrade path to true hybrid retrieval (`KEYWORD + PGVECTOR + RRF`) once `pgvector` is installed on PostgreSQL 18.7 and added to `backend/requirements.txt`.
- Requires applying migration `0008_phase44_knowledge_rag` and least-privilege `grs_app_runtime` grants on `knowledge_documents` and `knowledge_chunks` in PostgreSQL before running live PG integration tests.

## Verification Limitations

- Offline backend suite passed (`167 passed, 15 skipped, 0 failed` in `234.05s`), including focused RAG tests (`6 passed in 12.55s`).
- Frontend checks passed (`7/7` Vitest, `tsc -b && vite build`, `oxlint` `0 warnings / 0 errors`).
- Alembic head is `0008_phase44_knowledge_rag (head)`; offline PostgreSQL DDL compiled cleanly for `0007 -> 0008`.
- **NOT VERIFIED:** Live PostgreSQL migration `0008`, `grs_app_runtime` grants on KB tables, 15-test live PG integration suite, `pgvector` semantic retrieval (unavailable), live `GEMINI_API_KEY` RAG calls, and production readiness.
