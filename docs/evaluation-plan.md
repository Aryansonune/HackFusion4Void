# Evaluation Plan

> **Status:** Phases 1–4.5 Committed (`1e42048`); Phase 4.6 Implemented (Uncommitted; Stage 6 Verdict: `PASS WITH LIMITATIONS`). All automated Phase 4 checks use deterministic mocks/SQLite; live PostgreSQL (`0007`–`0010`), live Langfuse, live Gemini/ASR/RAG, `pgvector` semantic retrieval, browser E2E, and production readiness are **NOT VERIFIED**.

## 1. Guiding Principles

- All evaluations use **synthetic data only** (no real citizen PII).
- Metrics must come strictly from reproducible automated evaluation runs—never hardcoded or estimated.
- Similarity thresholds, duplicate-linking cutoffs, and ranking weights for hybrid retrieval must be **configurable** and calibrated against measured evaluation data.

## 2. Planned Measurable Dimensions (To Be Implemented in Later Phases)

1. **Multilingual Intake Structuring (English, Hindi, Marathi):**
   - Schema validity rate and required-field extraction completeness prior to citizen confirmation.
2. **Category Master Classification:**
   - Top-1 accuracy and macro-F1 evaluated against the verified official Category Master taxonomy.
3. **Deterministic Policy & Safety Invariants:**
   - 100% pass rate on automated tests verifying that sensitive cases require human review, cannot be auto-closed, and respect identity-hiding projections.
4. **Hybrid Retrieval & Duplicate Detection:**
   - Retrieval relevance (e.g., Recall@K / MRR on synthetic historical precedents) and duplicate-pair precision/recall while verifying individual grievance IDs remain preserved.
5. **Failure Recovery & Idempotency:**
   - Verification that repeated confirmation requests produce a single grievance record and transient LLM failures transition cleanly to retryable/fallback states.

## 3. Section 4.1 AI Core Verification Harnesses

Section 4.1 introduces deterministic verification foundations prior to implementing downstream agents (Section 4.2+):

- **Deterministic Mock Provider (`MockLLMProvider`):** Replays scripted valid JSON/Pydantic outputs, invalid structured payloads, rate-limit/timeout/unavailable errors, and auth/config errors with zero network calls or API keys for reproducible retry/backoff and failure-isolation verification.
- **Mocked Gemini SDK Contract Tests (`GeminiLLMProvider`):** Verifies `google-genai` `Client`, millisecond timeout configuration, single-attempt SDK HTTP setting (`HttpRetryOptions(attempts=1)`), JSON `response_schema` binding, token usage accounting, HTTP status error mapping, and secret redaction.
- **Automated Boundary Suites (`backend/tests/test_ai_foundation.py`):** Covers strict Pydantic v2 contracts, fail-closed model allowlist enforcement, EN/HI/MR PII redaction precision vs. civic-number preservation, prompt registry isolation, telemetry failure non-interference, and `AI_SYSTEM` audit-bridge persistence on migrated databases.

## 4. Section 4.2 Multilingual Intake & Speech Evaluation Coverage

- **Previously Reported Offline Backend Suite (`backend/tests/test_phase4_intake.py` within full `pytest --tb=short -q`):** `168` tests collected (`153 passed, 15 skipped, 0 failed, 0 errors`, with `15` opt-in PostgreSQL tests skipped when PG URL env vars are unset). Covers all 10 required languages (`mr`, `hi`, `en`, `kn`, `te`, `bho`, `gu`, `bn`, `ta`, `fr`) plus `mixed`/`uncertain`, unapproved category rejection, no-invention location checks, duplicate follow-up question filtering, draft edits, magic-byte & WAV duration audio validation, temp-file cleanup, Bhojpuri `UNSUPPORTED` ASR honesty handling, citizen ownership isolation, and atomic confirmation concurrency & rollback (**Finding A**, uncommitted).
- **Previously Reported Live PostgreSQL Integration Suite (User-Executed on isolated `grievance_test`):** `15` tests collected, **`15 passed, 0 failed, 0 skipped`** (`13.80s`, `Exit code: 0`), including `test_pg_phase42_concurrent_intake_confirmation_atomic` (Test 15). Does not constitute production-load or stress-test verification.
- **Previously Reported Frontend Component Suite (`frontend/src/components/IntakeWorkspace.test.tsx`):** **`7 passed`** (Vitest), `npm run build` passed, `npm run lint` passed (`0 warnings, 0 errors`), `git diff --check` passed. Covers JWT sign-in flow mocks, language capability alerts (including Bhojpuri `UNSUPPORTED` ASR), multi-turn text follow-up, voice upload + transcript editing, dirty-form save-before-confirm + failure recovery + unchanged-form skip + synchronous double-click protection (**Finding B**, uncommitted), and `CategoryOption` alignment (**Finding C**, uncommitted).
- **Explicitly NOT VERIFIED:**
  - Live `GEMINI_API_KEY` LLM structured extraction calls.
  - Live Gemini ASR speech transcription calls across all supported languages and noisy real-world rural audio.
  - Browser-based end-to-end testing (Playwright or equivalent).
  - Production deployment readiness or multi-worker load scaling.

## 5. Section 4.3 Intelligent Triage & Department Routing Verification

- **Reported Offline Backend Suite (`backend/tests/test_phase4_triage.py` + full `pytest --tb=short -q`):** `161 passed, 15 skipped, 0 failed` (`18 passed` focused with `test_audit_logs.py`). Covers strict `TriageModelOutput` validation (`P1`/`P2`/`P3`, bounded `0.0`–`1.0` confidence, `extra="forbid"`), taxonomy validation & hallucinated ID fallback, priority floor elevation without low-confidence downgrade, protected/sensitive/`P1` mandatory human review, provider unavailable/timeout/invalid-output deterministic fallback, no auto-reject/auto-close, PII-safe audit metadata, `ADMIN`-only RBAC (`403` for `CITIZEN`/`OFFICER`), human review `ACCEPT`/`MODIFY`/`REJECT` + double-review `409`, post-triage assignment/lifecycle compatibility, and SQLite `0007` upgrade/downgrade.
- **Reported Frontend Checks (Unchanged UI Scope):** Vitest `7 passed`, `tsc -b && vite build` passed, `oxlint` `0 warnings, 0 errors`.
- **Planned Quantitative Metrics (Once Live Evaluation Corpus Is Ready):** Category top-1 accuracy / macro-F1, department routing agreement with human reviewers, `P1` recall (zero false negatives on critical hazards), guardrail override rate, and fallback rate.
- **Explicitly NOT VERIFIED:**
  - Live `GEMINI_API_KEY` triage classification accuracy, latency, and multilingual reasoning quality.
  - PostgreSQL migration `0007_phase43_triage_routing` execution, `grs_app_runtime` grants, and live 15-test PG integration suite (SQLite verification does not prove PostgreSQL migration correctness).
  - Admin triage review UI and browser E2E flows.

## 6. Section 4.4 Knowledge Base & Keyword/Lexical RAG Verification (Hybrid Pending `pgvector`)

- **Verified Offline Backend Suite (`backend/tests/test_phase4_rag.py` + full `pytest --tb=short -q`):** **`167 passed, 15 skipped, 0 failed`** (`234.05s`; `6 passed in 12.55s` focused RAG tests). Covers:
  - Ingestion validation, `200_000`-byte cap, SHA-256 hashing, deterministic overlapping chunking, and `reciprocal_rank_fusion()` unit behavior.
  - Idempotent ingestion (`idempotent_skip=True`), version incrementing & automatic superseding of prior `ACTIVE` documents, and honest `pgvector` diagnostics (`KEYWORD_ONLY_PGVECTOR_UNAVAILABLE`).
  - RBAC enforcement, cross-department `403` isolation (`AI_RAG_ACCESS_DENIED`), and offline lexical retrieval evaluation (`Recall@3` and latency assertions on synthetic documents).
  - Strict citation verification stripping fabricated chunk IDs (`AI_RAG_CITATION_VALIDATION_FAILED`), low-evidence refusal, conflict detection, and PII-safe audit payloads.
  - SQLite `0008_phase44_knowledge_rag` downgrade/upgrade round-trip and offline PostgreSQL DDL compilation (`0007 -> 0008`).
- **Frontend Checks (Unchanged UI Scope):** Vitest `7 passed (7)`, `tsc -b && vite build` passed (`540ms`), `oxlint` `0 warnings, 0 errors`.
- **Explicitly NOT VERIFIED:**
  - True `pgvector` semantic retrieval and hybrid RRF quality (not installed locally in PostgreSQL 18.7 or `backend/.venv`).
  - Live PostgreSQL migration `0008_phase44_knowledge_rag`, `grs_app_runtime` grants on `knowledge_documents`/`knowledge_chunks`, and the 15-test PG integration suite.
  - Live `GEMINI_API_KEY` RAG answer faithfulness, citation accuracy, and latency on real policy corpora.
  - Officer/Admin KB/RAG UI and browser E2E flows.

## 7. Section 4.5 Deterministic Duplicate Detection & Grouping Verification

- **Verified Offline Backend Suite (`backend/tests/test_phase4_duplicates.py` + full `pytest --tb=short -q`):** **`171 passed, 15 skipped, 0 failed`** (`257.92s`; `4 passed in 8.17s` focused duplicate tests). Covers:
  - Deterministic additive scoring weights (`category=0.25`, `department=0.20`, `location=0.20`, `keywords=0.25`, `time_proximity=0.10`), configurable thresholds, repeatability, missing-field safety, and Unicode NFC normalization.
  - Advisory detection (`advisory_only=True`, `auto_action_taken=False`), non-PII candidate projections, self-grouping `422`, human group creation, manual member linking, duplicate-link `409`, and intact original grievance verification.
  - RBAC enforcement (`403` for citizens, cross-department officers, and un-cleared officers on sensitive grievances) with `DUPLICATE_ACCESS_DENIED` audit persistence.
  - Zero citizen PII or raw complaint text in `audit_logs`.
  - SQLite `0009_phase45_duplicate_detection` downgrade/upgrade round-trip and offline PostgreSQL DDL compilation (`0008 -> 0009`).
- **Explicitly NOT VERIFIED:**
  - Live PostgreSQL migration `0009`, `grs_app_runtime` grants on `duplicate_groups`/`duplicate_group_members`, and the 15-test live PG integration suite.
  - Cross-language/paraphrase semantic duplicate detection (requires future `pgvector` multilingual embeddings).
  - Officer/Admin duplicate-review UI and browser E2E flows.

## 8. Section 4.6 SLA Intelligence, Mock Escalation, Dispute Lifecycle, Observability & UI Verification

- **Verified Offline Backend Suite (Stage 6):** **`187 passed, 15 skipped, 0 failed`** (`235.79s`; `15` opt-in PG tests skipped), including `6` Stage 1 SLA tests, `3` Stage 2 SLA alert/mock escalation tests, `1` Stage 3 dispute/escalation lifecycle test (+ `12` Phase 3 lifecycle regressions), and `5` Stage 4 Langfuse observability tests.
- **Verified Frontend Suite:** Vitest **`12 passed (12)`** (`2` files: `5` `OperationsWorkspace` + `7` `IntakeWorkspace`), `tsc -b && vite build` passed (`263ms`), `oxlint` **`0 warnings and 0 errors`**.
- **Verified Live PostgreSQL M2 Suite (`127.0.0.1:55432/grievance_test` @ `0010_phase46_sla_escalations`):** **`15 passed in 20.25s`** (`grs_migrator` + `grs_app_runtime` non-superuser separation, `ACTIVE_ADVISORY_LOCKS=0`, all `13` operational tables empty post-test, catalog `20/30/800` preserved). Safety guards: **`31 passed in 0.49s`**.
- **Verified M3/M4 Focused AI & Phase 4 Batch (Mocked/SQLite):** **`72 passed in 75.13s`**.
- **Phase 4.11 Citizen Communication Intelligence (Mocked/SQLite):**
  - Offline backend tests cover multilingual (`en`, `hi`, `mr`) drafting & deterministic fallback, draft editing, approval/rejection/revision gates, `MockCommunicationDeliveryProvider` success/failure handling, citizen ownership isolation, and audit logging.
- **Phase 4.12 LangGraph Agent Orchestration (Mocked/SQLite + Browser QA):**
  - Backend focused + regression batch: **`48 passed in 100.67s`** (`test_phase412_workflows.py` `5/5` including 3-process restart checkpoint persistence, `test_phase411_communications.py`, `test_phase49_recommendations.py`, `test_audit_logs.py`, `test_ai_foundation.py`).
  - Frontend Vitest: **`5 test files, 24 passed`** (`WorkflowOrchestrationPanel.test.tsx`: `2/2`), `oxlint` **`0 warnings and 0 errors`**, `tsc -b && vite build` passed (`530ms`).
  - Browser QA (`http://127.0.0.1:5173/` against isolated synthetic SQLite demo backend): verified workflow start, `WAITING_FOR_REVIEW`, stage progression, cross-panel navigation, and responsive layout with `0` horizontal overflow and `0` console errors across `1440×900`, `820×1180`, and `390×844`.
- **Phase 4.13 Controlled Workflow Automation (Implemented, Mocked/SQLite):**
  - Backend focused + regression batch: **`51 passed in 118.11s`** (`test_phase413_automation.py` `3/3`, `test_phase412_workflows.py` `5/5`, `test_phase411_communications.py`, `test_phase49_recommendations.py`, `test_audit_logs.py`, `test_ai_foundation.py`).
  - Frontend Vitest: **`6 test files, 26 passed`** (`AutomationPanel.test.tsx`: `2/2`), `oxlint` **`0 warnings and 0 errors`**, `tsc -b && vite build` passed (`295ms`).
- **Phase 4.14 AI Evaluation & Observability (Implemented, Mocked/SQLite + Bounded Live Smoke):**
  - Versioned 15-case synthetic dataset (`4.14.0-synthetic-v1`) covering EN/HI/MR multilingual, expired SOP exclusion, unauthorized department/sensitive exclusion, prompt-injection resilience, invalid structured output fallback, and insufficient evidence.
  - Backend focused + regression batch: **`64 passed in 136.43s`** (`test_phase414_evaluations.py` `6/6`, `test_phase413_automation.py`, `test_phase412_workflows.py`, `test_phase411_communications.py`, `test_phase49_recommendations.py`, `test_audit_logs.py`, `test_ai_foundation.py`).
  - Frontend Vitest: **`7 test files, 29 passed`** (`EvaluationObservabilityTab.test.tsx`: `2/2`), `oxlint` **`0 warnings and 0 errors`**, `tsc -b && vite build` passed (`382ms`).
  - Bounded live Gemini smoke (`mode="gemini"`, `max_cases=1`, `EVAL-01`, `gemini-2.5-flash`): executed (`schema_valid=True`, `citation_valid=True`, `latency_ms=3143`, flagged `insufficient_evidence=True != expected False`).
- **Explicitly NOT VERIFIED:**
  - Live Langfuse SDK / deployment (`langfuse_enabled=False`, `langfuse_configured=False` in `.env`).
  - Full dual-role `test_postgres_integration.py` run (blocked in non-interactive agent shell without `grs_migrator`/`grs_app_runtime` passwords).
