# ADR 0003: Phase 4 Section 4.1 AI Core, Contracts & Foundation

- **Status:** Accepted (Phase 4, Section 4.1)
- **Date:** 2026-12-12

## Context

Before implementing domain AI agents (Intake, Policy, RAG, Duplicate Detection, Routing, Investigation, Resolution, Communication) or LangGraph orchestration in later Phase 4 sections, the backend requires a hardened, provider-independent AI invocation layer aligned with Phases 1–3 guarantees:

- `category_policy.py` remains the deterministic policy source of truth.
- AI components must never directly mutate grievance lifecycle statuses, assignments, or auto-close protected complaints.
- Confidential citizen fields and API credentials must never leak into logs, errors, telemetry records, or append-only `audit_logs`.

## Decisions

1. **Provider-Independent `LLMGateway` (`backend/app/ai/gateway.py`):**
   - Exposes `LLMProvider` protocol and `LLMGateway.execute_structured(AIRequest) -> AIResponse[BaseModel]`.
   - Enforces fail-closed allowlist verification (`require_approved_model`) prior to any provider invocation across both real and mock providers.
   - Owns bounded retries with capped exponential backoff strictly for transient error codes (`TIMEOUT`, `RATE_LIMITED`, `PROVIDER_UNAVAILABLE`), failing immediately on non-retryable errors (`AUTH_FAILURE`, `INVALID_REQUEST`, `INVALID_STRUCTURED_OUTPUT`, `UNAPPROVED_MODEL`, `CONFIGURATION_ERROR`).
2. **Official `google-genai` Adapter & Deterministic Mock (`backend/app/ai/providers/`):**
   - `GeminiLLMProvider` integrates `google-genai==3.9.0`, converts `timeout_seconds` cleanly to `HttpOptions(timeout=timeout_ms)` with SDK internal HTTP retries disabled (`HttpRetryOptions(attempts=1)`) so gateway retry/telemetry accounting remains exact.
   - `MockLLMProvider` enables scripted deterministic testing (valid/invalid structured outputs, sequential transient retries, failures) without weakening model-allowlist invariants.
3. **Strongly Typed Contracts & Safe Errors (`backend/app/ai/contracts.py`, `errors.py`):**
   - Uses frozen, `extra="forbid"` Pydantic v2 models (`AIRequest`, `AIResponse`, `ModelMetadata`, `TokenUsage`, `NormalizedAIError`, `AgentExecutionMetadata`, `RedactionResult`, `AITelemetryRecord`).
   - Normalizes exceptions and strips API keys / Bearer tokens / JWT fragments before logging or raising.
4. **Centralized Config & Coordinated Allowlists (`backend/app/config.py`, `backend/app/ai/config.py`):**
   - Stores AI runtime configuration alongside existing `Settings` while preserving Phase 3 `approved_audit_model_names` independently.
5. **Deterministic Multilingual PII Redaction (`backend/app/ai/redaction.py`):**
   - Masks emails, Indian phones, Aadhaar/PAN-like numbers, labeled IDs, and secrets; escalates sensitive/identity-hiding cases to `STRICT_PROTECTED` covering English, Hindi, and Marathi self-identification/address phrases while documenting deterministic regex boundaries.
6. **Versioned Prompt Registry & Telemetry Isolation (`backend/app/ai/prompt_registry.py`, `telemetry.py`):**
   - Separates static system instructions from delimited `<untrusted_grievance_data>` variables and guarantees telemetry/sink failures produce warnings without failing AI execution.
7. **Phase 3 Audit Bridge (`backend/app/ai/audit_bridge.py`):**
   - Registers strict metadata schema `AI_GATEWAY_EXECUTED` via `register_audit_event_schema()` with a deterministic summary template and persists `AI_SYSTEM` / `SYSTEM` audit entries through `audit_service.py`.

## Scope Boundaries

- Section 4.1 implements foundation infrastructure only; no domain agents, embeddings/pgvector, LangGraph workflows, frontend changes, or new database migrations are included.
