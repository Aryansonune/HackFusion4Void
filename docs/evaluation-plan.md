# Evaluation Plan

> **Status:** Phase 1 Baseline. No thresholds, accuracy claims, or synthetic results are invented prior to inspecting the official Category Master dataset and running real evaluations.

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
