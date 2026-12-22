# ADR 0004: Phase 4 Section 4.2 Multilingual & Multimodal Conversational Grievance Intake

- **Status:** Accepted (Phase 4, Section 4.2)
- **Date:** 2026-12-13

## Context

Citizens frequently submit grievances in colloquial, conversational, or voice-recorded speech across regional languages. Section 4.2 builds a citizen-facing conversational text and voice intake pipeline directly atop Phase 4.1 (`LLMGateway`, PII redaction, prompt registry, audit bridge) and Phase 3 (`submit_grievance`, `category_policy.py`, JWT RBAC, append-only audits), without allowing AI outputs to bypass deterministic category safeguards or auto-submit complaints.

## Architecture & Decisions

1. **Draft Persistence & Migration (`0006_phase4_intake_drafts`):**
   - Preserves migrations `0001`–`0005` untouched and adds migration `0006_phase4_intake_drafts`:
     - Expands `grievances` CHECK constraint `ck_grievances_valid_input_language` to allow all 10 required languages plus `mixed`: `('en', 'hi', 'mr', 'kn', 'te', 'bho', 'gu', 'bn', 'ta', 'fr', 'mixed')` (preserving existing SQLite immutability/delete triggers across batch table alteration).
     - Adds `intake_drafts` and `intake_turns` owned strictly by `citizen_user_id` (`ACTIVE`, `READY_FOR_REVIEW`, `CONFIRMED_SUBMITTED`, `ABANDONED`), enforcing bounded conversation turns (`intake_max_turns=20`), `1:1` unique link (`uq_intake_drafts_submitted_grievance`) once confirmed, and zero permanent audio storage.
2. **Speech-to-Text Abstraction (`backend/app/ai/speech/`):**
   - Defines `SpeechProvider` protocol, `SpeechGateway`, `GeminiSpeechProvider` (`google-genai` `Part.from_bytes`), and zero-network `MockSpeechProvider`.
   - `audio_validation.py` verifies magic byte signatures (`WAV`, `MP3`, `OGG`, `WebM`, `MP4/M4A`, `FLAC`, `AAC`), parses WAV headers cleanly, enforces upload size (`speech_max_audio_bytes=5MB`) and duration limits (`speech_max_duration_seconds=120s`), uses private `tempfile.NamedTemporaryFile(delete=False)` cleaned up unconditionally in `finally:`, and never logs raw audio bytes.
   - **Honest Speech Language Guard:** Gemini multimodal audio documents support for `mr`, `hi`, `en`, `kn`, `te`, `gu`, `bn`, `ta`, and `fr`, whereas Bhojpuri (`bho`) lacks official Gemini ASR support documentation. `GeminiSpeechProvider` and `MockSpeechProvider` never silently relabel Hindi ASR output as verified Bhojpuri recognition; Bhojpuri audio hints surface `uncertain` status + warnings so citizens manually verify transcripts and language.
3. **Provider Isolation Outside Database Locks:**
   - Conversational extraction and transcription run strictly outside open database transactions/locks:
     1) Short read snapshot loads draft history & public Category Master descriptors, then closes (`db.rollback()`).
     2) Redaction (`redact_grievance_text`), SpeechGateway, and LLMGateway run without DB locks.
     3) Short atomic write transaction validates draft state, updates draft/turns, validates `candidate_category_id` against `grievance_category_master` (nullifying hallucinated IDs), and attaches `AI_GATEWAY_EXECUTED` + `AI_INTAKE_STRUCTURED` audit records.
4. **Citizen Review & Confirmation Gate (`/api/v1/intake/drafts/{id}/confirm`):**
   - Only `CITIZEN` role owners may access or mutate their own drafts (`404` for other users; `401` unauthenticated; `403` wrong role).
   - `PATCH /api/v1/intake/drafts/{id}` supports editing category, title, complaint description, transcript, confirmed language, and location fields.
   - `POST /api/v1/intake/drafts/{id}/confirm` requires `confirm_submission=true` (`StrictBool`) and `Idempotency-Key`, checks completeness, and delegates strictly to Phase 3 `submit_grievance()` (no parallel submission path).
5. **Frontend Integration (`frontend/src/`):**
   - Accessible React + TypeScript UI wired to real Phase 3 JWT login/register (`/api/v1/auth/login`, `/api/v1/auth/register`), `/api/v1/categories`, and `/api/v1/intake/*` endpoints, featuring language/ASR capability display, MediaRecorder + audio file upload, transcript editor, multi-turn conversation thread, editable draft form, and unchecked-by-default explicit confirmation gate.

## PostgreSQL `grs_app_runtime` Least-Privilege Grants (for Migration `0006`)

When applying migration `0006` to `grievance_test` / runtime databases as `grs_migrator`, grant only the minimal Phase 4.2 runtime table privileges without granting `DELETE`, `TRUNCATE`, or DDL rights:

```sql
REVOKE ALL ON TABLE public.intake_drafts, public.intake_turns FROM PUBLIC, grs_app_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.intake_drafts TO grs_app_runtime;
GRANT SELECT, INSERT ON TABLE public.intake_turns TO grs_app_runtime;
```

## Language Support Matrix (Text vs. Speech)

| Code | Language | Text Extraction Status | Speech ASR (`GeminiSpeechProvider`) | Offline Test Evidence | Known Limitations |
|---|---|---|---|---|---|
| `mr` | Marathi | Supported (Schema + Prompt) | Documented | Offline mock & API submission tested | Colloquial rural dialects may need clarification turn |
| `hi` | Hindi / Hinglish | Supported (Devanagari & transliterated) | Documented | Offline mock & API submission tested | Hinglish transliteration ambiguous with related dialects |
| `en` | English | Supported | Documented | Offline mock & API submission tested | Regional accents require citizen transcript check |
| `kn` | Kannada | Supported | Documented | Offline mock & API submission tested | Live Kannada ASR accuracy unmeasured locally |
| `te` | Telugu | Supported | Documented | Offline mock & API submission tested | Live Telugu ASR accuracy unmeasured locally |
| `bho` | Bhojpuri | Supported (`bho` distinct from `hi`) | Unsupported (Honest uncertainty) | Offline mock + Bhojpuri guard tested | No official Gemini ASR support; never mislabeled as Hindi |
| `gu` | Gujarati | Supported | Documented | Offline mock & API submission tested | Live Gujarati ASR accuracy unmeasured locally |
| `bn` | Bengali | Supported | Documented | Offline mock & API submission tested | Live Bengali ASR accuracy unmeasured locally |
| `ta` | Tamil | Supported | Documented | Offline mock & API submission tested | Live Tamil ASR accuracy unmeasured locally |
| `fr` | French | Supported | Documented | Offline mock & API submission tested | Live French ASR accuracy unmeasured locally |
