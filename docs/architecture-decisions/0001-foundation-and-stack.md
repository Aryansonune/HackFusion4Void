# ADR 0001: Foundation Stack and Core Architectural Boundaries

- **Status:** Accepted (Phase 1)
- **Date:** 2026-12-11

## Context

We are building an Agentic AI-powered Intelligent Grievance Redressal System under a ₹0 budget constraint while maintaining production-grade reliability, privacy, auditability, and measurable evaluation on an 8 GB RAM development laptop.

## Decisions

1. **Frontend:** React + TypeScript + Vite (`react-ts`) for low local resource usage and compile-time API contract safety.
2. **Backend:** Python + FastAPI as the single policy, validation, and API boundary.
3. **Deterministic Policy Separation:** Sensitive classification escalation, identity-hiding rules, and human-review locks are enforced deterministically in backend code, independent of LLM outputs.
4. **Idempotency & Explicit States:** Citizen grievance confirmation will use idempotent confirmation semantics and persisted workflow states (to be implemented in later phases).
5. **Cloud Free-Tier Infrastructure Plan:** PostgreSQL + `pgvector` (Supabase free tier), free-tier LLM provider (selected after testing), and Langfuse observability, keeping local RAM usage low without compromising architecture.

## Consequences

- Phase 1 implements only the project skeleton, documentation baseline, pinned dependencies, and a minimal `/health` endpoint.
- Database schemas, agent graphs, authentication, and business logic remain deferred until datasets and policies are verified in subsequent phases.
