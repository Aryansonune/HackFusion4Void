# Security and Privacy Architecture

> **Status:** Phase 1 Baseline (design contract; implementation begins in later phases after inspecting verified datasets and policies).

## 1. Core Governance Invariant

- **Deterministic Policy Enforcement Separate from LLM Decisions:**
  - LLMs may assist with structuring, translation/normalization, and candidate categorization.
  - Hard governance rules—sensitivity classification escalations, identity-hiding enforcement, human-review locks, and auto-closure prohibitions—must be enforced deterministically in backend code (`AI_SYSTEM` proposals never override deterministic backend policy guards).

## 2. Multi-Layer Privacy Protection

Regex or pattern matching alone **does not guarantee complete PII protection** (for example, contextual identifiers, names in Hindi/Marathi/English transliteration, or narrative clues can bypass static regexes). Therefore, privacy protection is designed across four layers:

1. **External LLM Requests:**
   - Minimize and sanitize payloads before external model invocation (deterministic masking + structured field exclusion where identity-hiding applies).
   - Never transmit protected identity vault fields to external LLM providers.
2. **Observability (Langfuse & Application Logs):**
   - Scrub sensitive fields and PII before emitting traces or structured logs.
   - Never expose raw chain-of-thought to citizens or store unredacted citizen identity data in observability spans.
3. **Storage Isolation:**
   - Separate protected citizen identity attributes from operational/searchable grievance text and vector embeddings when identity-hiding policies apply.
4. **Role-Based Data Access (RBAC):**
   - Enforce view-level projections on the backend so citizens, standard officers, and authorized sensitive-case reviewers receive only fields permitted by their role.

## 3. Auditability & Safe Notifications

- Every automated action is recorded in an immutable audit log under actor `AI_SYSTEM`.
- All notifications in this system are **simulated only**; no real emails, SMS, WhatsApp messages, or government dispatches are ever triggered.
