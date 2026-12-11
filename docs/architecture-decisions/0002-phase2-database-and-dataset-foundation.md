# ADR 0002: Phase 2 Database Schema and Idempotent Dataset Foundation

- **Status:** Accepted (Phase 2)
- **Date:** 2026-12-11

## Context

Phase 2 integrates the three HackFusion 4.0 synthetic datasets (`department_directory`, `grievance_category_master`, and `mock_grievance_history`) into a PostgreSQL-compatible relational foundation without introducing LLMs, embeddings, RAG, or autonomous agents.

## Inspection Findings

1. All three CSV inputs include UTF-8 BOMs (`\ufeff`), requiring `utf-8-sig` reading.
2. Each dataset includes additional columns beyond the summary list in the Participant Dataset Usage Guide:
   - `department_directory.csv`: 10 columns (adds `is_real_contact`, `notes`)
   - `grievance_category_master.csv`: 12 columns (adds `responsible_department`, `policy_note`)
   - `mock_grievance_history.csv`: 20 columns (adds `data_origin`; `resolution_date` and `resolution_text` are nullable for `Submitted`/`In Progress` rows)
3. Provenance: `data/synthetic/mock_grievance_history.csv` is the original supplied CSV; `department_directory.csv` and `grievance_category_master.csv` in `data/synthetic/` are reconstructed CSVs matching the exact records provided in the project conversation.

## Decisions

1. **Three Separate Normalized Tables:** Keep `department_directory`, `grievance_category_master`, and `mock_grievance_history` in separate tables preserving all original IDs and source columns.
2. **Pre-Insert Validation Gate:** Validate headers, types, uniqueness, date ordering, and all three foreign keys in memory before writing any rows.
3. **Dialect-Aware Idempotent Upsert:** Use `postgresql.insert(...).on_conflict_do_update(...)` for PostgreSQL and `sqlite.insert(...).on_conflict_do_update(...)` for isolated SQLite test databases in batched parent-to-child order.
4. **Authoritative Policy Reader:** Read `sensitive`, `identity_hiding`, `sla_days`, `default_priority`, and `auto_resolution_allowed` exclusively from `grievance_category_master` with zero hardcoded category IDs; `sensitive OR identity_hiding` deterministically requires human review and blocks automatic closure.
5. **Non-Blocking `/health`:** Database engine creation remains lazy so Phase 1 `/health` checks require no database connection.
