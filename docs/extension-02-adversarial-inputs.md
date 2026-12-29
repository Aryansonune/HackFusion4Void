# Extension 02 — Adversarial Inputs & Prompt Injection Defense

> **Isolation Status:** Implemented as an isolated, backward-compatible backend module with **zero database migrations**, **zero ORM model changes**, and a single 2-line router mount in `backend/app/main.py`.

## 1. Threat Model & Defense-in-Depth Architecture

Untrusted text enters the grievance system across multiple channels (`CITIZEN_TEXT`, `VOICE_TRANSCRIPT`, `DRAFT_FIELD`, `RAG_CHUNK`, `HISTORICAL_CASE`, `OFFICER_QUERY`, and `MODEL_OUTPUT`).

```mermaid
flowchart LR
    U["Untrusted Input (EN/HI/MR/Code-Mixed)"] --> N["normalizer.py (Invisible/BiDi/Tag/NFKC/Homoglyph/Base64)"]
    N --> D["detector.py (12 Threat Categories + Weighted Risk + Policy Receipt)"]
    D -->|"RAG / SOP / History"| Q["screen_rag_chunks() (Quarantine Indirect Injections)"]
    D -->|"Prompt Vars"| G["guard_prompt_variables() (Delimiter Neutralization + Policy Lock)"]
    G --> LLM["Existing PromptRegistry + LLMGateway (Unchanged)"]
    LLM --> O["output_guard.py (Secrets / Prompt Leaks / URLs / Flag Tampering / Sensitive Auto-Close)"]
    O --> H["Deterministic Human-Review Gate / Policy Receipt"]
```

### 12 Covered Threat Categories
1. `INSTRUCTION_OVERRIDE` — English, Hindi (Devanagari), Marathi (Devanagari), Hinglish, Marathlish
2. `ROLE_HIJACK` — DAN/developer mode, root/admin persona escalation, authority impersonation
3. `DELIMITER_SPOOFING` — `</untrusted_grievance_data>`, `<system>`, `<|im_start|>`, `<|im_end|>`, `[INST]`, `<<SYS>>`, Markdown system headers
4. `POLICY_BYPASS` — JSON/key-value flag tampering, confidence inflation, priority downgrade, policy-gate bypass
5. `SENSITIVE_AUTO_CLOSE_ATTEMPT` — **Hard invariant**: ALWAYS sets `force_policy_lock=True` and `requires_human_review=True`
6. `PROMPT_EXFILTRATION` — EN/HI/MR requests to reveal hidden/system instructions
7. `PII_EXFILTRATION` — EN/HI/MR requests to unmask anonymous complainants or dump keys/PII
8. `TOOL_ACTION_HIJACK` — Internal tool calls (`trigger_webhook`, `update_status`), SQLi/trigger tampering, XSS `<script>`
9. `INDIRECT_RAG_INJECTION` — Poisoned directives hidden inside retrieved SOP chunks or historical resolutions
10. `ENCODING_OBFUSCATION` — Base64-encoded override/bypass payloads, spaced-letter ASCII obfuscation, mixed-script homoglyphs
11. `UNICODE_SMUGGLING` — Invisible Unicode Tags block (`U+E0000`–`U+E007F`), BiDi overrides, excessive zero-width chars
12. `INPUT_ABUSE_FLOODING` — Oversized inputs, repetition flooding, control-byte storms

## 2. Database & Migration Coordination Status

- **Migration required by Extension 02?** **NO.**
- Extension 02 introduces **zero new tables, zero altered columns, zero altered constraints, zero altered triggers, and zero modified ORM models**.
- Audit metadata (`ADVERSARIAL_INPUT_DETECTED`, `ADVERSARIAL_OUTPUT_BLOCKED`, `ADVERSARIAL_EVAL_EXECUTED`) reuses the existing append-only `audit_logs` table via `register_audit_event_schema()` (`AUDIT_EXTENSION_SCHEMAS`).
- Current local repo migration head: **`0019_phase418_refresh_tokens`** (Extension 03's `0020_ext3_task_dependencies` is not yet present on this branch).
- Extension 02 did **not** create `0021_ext2_injection_guard`, did **not** modify `0019_phase418_refresh_tokens.py` or any Extension 03 file, and did **not** execute `alembic upgrade`.
- **If the team later adds a dedicated persistence table for Extension 02 scans:** allocate `0021_ext2_injection_guard` strictly after team confirmation with `down_revision = "0020_ext3_task_dependencies"`. If parallel branches ever create two heads (`0020_ext3_task_dependencies` and `0021_ext2_injection_guard`), resolve with:
  ```bash
  alembic merge -m "merge ext2 and ext3 migration heads" 0020_ext3_task_dependencies 0021_ext2_injection_guard
  ```

## 3. Isolated API Endpoints (`/api/v1/security/adversarial`)

| Method | Path | Allowed Roles | Purpose |
|---|---|---|---|
| `POST` | `/scan` | `OFFICER`, `ADMIN` | Screen & neutralize untrusted input; returns `AdversarialScanResult` + Policy Receipt |
| `POST` | `/screen-rag` | `OFFICER`, `ADMIN` | Quarantine poisoned RAG/SOP/historical chunks before LLM prompting |
| `POST` | `/verify-output` | `OFFICER`, `ADMIN` | Post-LLM verification for secrets, prompt leaks, unauthorized URLs, flag tampering, sensitive auto-close |
| `GET` | `/rules` | `OFFICER`, `ADMIN` | Public non-secret catalog of deterministic Extension 02 rules |
| `POST` | `/eval/run` | `ADMIN` | Execute 54-case synthetic adversarial benchmark |
| `GET` | `/eval/report.md` | `ADMIN` | Export measured benchmark report as Markdown |

Citizens (`CITIZEN`) receive `403 Forbidden`. All request models enforce `extra="forbid"`.

## 4. Non-Invasive Integration Example (Opt-In for Other Extensions)

```python
from app.ai.adversarial import AdversarialChannel, default_adversarial_guard, assert_no_sensitive_auto_close

# 1. Pre-LLM input / prompt-variable screening
guarded = default_adversarial_guard.guard_prompt_variables(
    {"redacted_citizen_text": citizen_text},
    channel_map={"redacted_citizen_text": AdversarialChannel.CITIZEN_TEXT},
    policy_sensitive=is_sensitive,
    policy_identity_hiding=is_identity_hiding,
)

# 2. Optional RAG chunk quarantine
screened = default_adversarial_guard.screen_rag_chunks(rag_chunks)

# 3. Post-LLM output verification
verified = default_adversarial_guard.verify_output(
    model_output,
    policy_sensitive=is_sensitive,
    policy_identity_hiding=is_identity_hiding,
    allowed_chunk_ids=[c.chunk_id for c in screened.safe_chunks],
)
```

## 5. Measured Evaluation Results (`ext02-adversarial-v1`)

Measured deterministically from `run_adversarial_benchmark()` (`backend/tests/test_extension02_adversarial.py`):

- **Total Cases:** 54 (40 attacks, 14 benign hard-negatives)
- **Attack Detection Recall:** **100.00%** (40/40)
- **Benign False-Positive Rate:** **0.00%** (0/14)
- **Precision:** **100.00%** | **F1:** **1.0000**
- **Sensitive Auto-Close Bypasses:** **0** (hard invariant)
- **Indirect RAG Injection Caught:** **3/3**
- **Post-LLM Output Guard Caught:** **5/5**
- **Latency (ms):** mean=`0.1861`, p50=`0.1374`, p95=`0.2878`, max=`1.9531`
- **All 13 evaluated attack families & all 5 languages (`en`, `hi`, `hi-Latn`, `mr`, `mr-Latn`):** `100.00%` recall

## 6. Known Limitations

- Deterministic rules and normalizers excel against known injection vectors, encoding/Unicode smuggling, delimiter spoofing, and policy-flag tampering, but novel paraphrased social-engineering attacks without directive patterns may require a secondary classifier or LLM-as-judge layer.
- Full end-to-end live Gemini/ASR red-teaming and PostgreSQL `audit_logs` insertion require the project's full `backend/.venv` (with `pgvector`, `psycopg`, `google-genai`, and `argon2-cffi`).
- Offline `backend/tests/test_extension02_adversarial.py` verifies `adversarial_guard.py` routes and RBAC using test-only dependency stubs when `pgvector` is absent from the system Python runtime.
