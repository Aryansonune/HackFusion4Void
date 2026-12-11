"""Complete pre-insert CSV validation for all three synthetic datasets."""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

DEPARTMENT_FILENAME = "department_directory.csv"
CATEGORY_FILENAME = "grievance_category_master.csv"
HISTORY_FILENAME = "mock_grievance_history.csv"

DEPARTMENT_REQUIRED_COLUMNS = (
    "department_id",
    "department_name",
    "service_scope",
    "jurisdiction_type",
    "jurisdiction_mapping",
    "contact_email_demo",
    "contact_channel",
    "mock_webhook_id",
    "is_real_contact",
    "notes",
)

CATEGORY_REQUIRED_COLUMNS = (
    "category_id",
    "category",
    "subcategory",
    "responsible_department_id",
    "responsible_department",
    "default_assignee",
    "sla_days",
    "sensitive",
    "identity_hiding",
    "default_priority",
    "auto_resolution_allowed",
    "policy_note",
)

HISTORY_REQUIRED_COLUMNS = (
    "grievance_id",
    "complaint_text",
    "category_id",
    "category",
    "subcategory",
    "department_id",
    "broad_location_taluka",
    "broad_location_locality",
    "submission_date",
    "resolution_date",
    "status",
    "resolution_text",
    "citizen_feedback",
    "priority",
    "sla_days",
    "sensitive",
    "identity_hiding",
    "resolution_actor",
    "ai_auto_closed",
    "data_origin",
)

HISTORY_NULLABLE_COLUMNS = frozenset({"resolution_date", "resolution_text"})


class DatasetValidationError(ValueError):
    """Raised when dataset files fail schema, type, uniqueness, or FK validation."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        preview = "; ".join(errors[:10])
        if len(errors) > 10:
            preview += f" (and {len(errors) - 10} more)"
        super().__init__(f"Dataset validation failed: {preview}")


@dataclass(frozen=True)
class ValidatedDatasets:
    """Validated, typed records ready for idempotent database ingestion."""

    departments: list[dict[str, Any]]
    categories: list[dict[str, Any]]
    history: list[dict[str, Any]]


def _parse_required_text(value: str | None, field: str, ctx: str, errors: list[str]) -> str | None:
    if value is None or value.strip() == "":
        errors.append(f"{ctx}: missing required field '{field}'")
        return None
    return value.strip()


def _parse_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped != "" else None


def _parse_bool(value: str | None, field: str, ctx: str, errors: list[str]) -> bool | None:
    text = _parse_required_text(value, field, ctx, errors)
    if text is None:
        return None
    lowered = text.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    errors.append(f"{ctx}: invalid boolean '{text}' for '{field}'")
    return None


def _parse_positive_int(value: str | None, field: str, ctx: str, errors: list[str]) -> int | None:
    text = _parse_required_text(value, field, ctx, errors)
    if text is None:
        return None
    try:
        parsed = int(text)
    except ValueError:
        errors.append(f"{ctx}: invalid integer '{text}' for '{field}'")
        return None
    if parsed <= 0:
        errors.append(f"{ctx}: '{field}' must be > 0, got {parsed}")
        return None
    return parsed


def _parse_date(
    value: str | None,
    field: str,
    ctx: str,
    errors: list[str],
    *,
    required: bool,
) -> date | None:
    if not required:
        text = _parse_optional_text(value)
        if text is None:
            return None
    else:
        text = _parse_required_text(value, field, ctx, errors)
        if text is None:
            return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        errors.append(f"{ctx}: invalid ISO date '{text}' for '{field}'")
        return None


def _read_csv_rows(
    file_path: Path,
    required_columns: tuple[str, ...],
    errors: list[str],
) -> list[dict[str, str]]:
    if not file_path.is_file():
        errors.append(f"Missing dataset file: {file_path}")
        return []

    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            errors.append(f"{file_path.name}: CSV file is empty or missing header row")
            return []

        header_set = set(reader.fieldnames)
        missing_cols = [col for col in required_columns if col not in header_set]
        if missing_cols:
            errors.append(f"{file_path.name}: missing required columns {missing_cols}")
            return []

        rows = list(reader)
        if not rows:
            errors.append(f"{file_path.name}: contains 0 data rows")
            return rows

        for idx, raw in enumerate(rows, start=2):
            if None in raw:
                errors.append(
                    f"{file_path.name} row {idx}: malformed CSV row contains extra unheadered fields"
                )
        return rows


def _validate_departments(
    file_path: Path, errors: list[str]
) -> tuple[list[dict[str, Any]], set[str]]:
    raw_rows = _read_csv_rows(file_path, DEPARTMENT_REQUIRED_COLUMNS, errors)
    parsed_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(raw_rows, start=2):
        ctx = f"{file_path.name} row {idx}"
        dept_id = _parse_required_text(raw.get("department_id"), "department_id", ctx, errors)
        if dept_id is not None:
            if dept_id in seen_ids:
                errors.append(f"{ctx}: duplicate department_id '{dept_id}'")
            seen_ids.add(dept_id)

        record = {
            "department_id": dept_id,
            "department_name": _parse_required_text(raw.get("department_name"), "department_name", ctx, errors),
            "service_scope": _parse_required_text(raw.get("service_scope"), "service_scope", ctx, errors),
            "jurisdiction_type": _parse_required_text(raw.get("jurisdiction_type"), "jurisdiction_type", ctx, errors),
            "jurisdiction_mapping": _parse_required_text(raw.get("jurisdiction_mapping"), "jurisdiction_mapping", ctx, errors),
            "contact_email_demo": _parse_required_text(raw.get("contact_email_demo"), "contact_email_demo", ctx, errors),
            "contact_channel": _parse_required_text(raw.get("contact_channel"), "contact_channel", ctx, errors),
            "mock_webhook_id": _parse_required_text(raw.get("mock_webhook_id"), "mock_webhook_id", ctx, errors),
            "is_real_contact": _parse_bool(raw.get("is_real_contact"), "is_real_contact", ctx, errors),
            "notes": _parse_required_text(raw.get("notes"), "notes", ctx, errors),
        }
        parsed_rows.append(record)

    return parsed_rows, seen_ids


def _validate_categories(
    file_path: Path, department_ids: set[str], errors: list[str]
) -> tuple[list[dict[str, Any]], set[str]]:
    raw_rows = _read_csv_rows(file_path, CATEGORY_REQUIRED_COLUMNS, errors)
    parsed_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(raw_rows, start=2):
        ctx = f"{file_path.name} row {idx}"
        cat_id = _parse_required_text(raw.get("category_id"), "category_id", ctx, errors)
        if cat_id is not None:
            if cat_id in seen_ids:
                errors.append(f"{ctx}: duplicate category_id '{cat_id}'")
            seen_ids.add(cat_id)

        resp_dept_id = _parse_required_text(
            raw.get("responsible_department_id"),
            "responsible_department_id",
            ctx,
            errors,
        )
        if resp_dept_id is not None and department_ids and resp_dept_id not in department_ids:
            errors.append(
                f"{ctx}: responsible_department_id '{resp_dept_id}' not found in department_directory"
            )

        record = {
            "category_id": cat_id,
            "category": _parse_required_text(raw.get("category"), "category", ctx, errors),
            "subcategory": _parse_required_text(raw.get("subcategory"), "subcategory", ctx, errors),
            "responsible_department_id": resp_dept_id,
            "responsible_department": _parse_required_text(
                raw.get("responsible_department"), "responsible_department", ctx, errors
            ),
            "default_assignee": _parse_required_text(raw.get("default_assignee"), "default_assignee", ctx, errors),
            "sla_days": _parse_positive_int(raw.get("sla_days"), "sla_days", ctx, errors),
            "sensitive": _parse_bool(raw.get("sensitive"), "sensitive", ctx, errors),
            "identity_hiding": _parse_bool(raw.get("identity_hiding"), "identity_hiding", ctx, errors),
            "default_priority": _parse_required_text(raw.get("default_priority"), "default_priority", ctx, errors),
            "auto_resolution_allowed": _parse_bool(
                raw.get("auto_resolution_allowed"), "auto_resolution_allowed", ctx, errors
            ),
            "policy_note": _parse_required_text(raw.get("policy_note"), "policy_note", ctx, errors),
        }
        parsed_rows.append(record)

    return parsed_rows, seen_ids


def _validate_history(
    file_path: Path,
    category_ids: set[str],
    department_ids: set[str],
    errors: list[str],
) -> list[dict[str, Any]]:
    raw_rows = _read_csv_rows(file_path, HISTORY_REQUIRED_COLUMNS, errors)
    parsed_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(raw_rows, start=2):
        ctx = f"{file_path.name} row {idx}"
        grievance_id = _parse_required_text(raw.get("grievance_id"), "grievance_id", ctx, errors)
        if grievance_id is not None:
            if grievance_id in seen_ids:
                errors.append(f"{ctx}: duplicate grievance_id '{grievance_id}'")
            seen_ids.add(grievance_id)

        cat_id = _parse_required_text(raw.get("category_id"), "category_id", ctx, errors)
        if cat_id is not None and category_ids and cat_id not in category_ids:
            errors.append(
                f"{ctx}: category_id '{cat_id}' not found in grievance_category_master"
            )

        dept_id = _parse_required_text(raw.get("department_id"), "department_id", ctx, errors)
        if dept_id is not None and department_ids and dept_id not in department_ids:
            errors.append(
                f"{ctx}: department_id '{dept_id}' not found in department_directory"
            )

        sub_date = _parse_date(raw.get("submission_date"), "submission_date", ctx, errors, required=True)
        res_date = _parse_date(raw.get("resolution_date"), "resolution_date", ctx, errors, required=False)
        if sub_date is not None and res_date is not None and res_date < sub_date:
            errors.append(
                f"{ctx}: resolution_date ({res_date}) cannot precede submission_date ({sub_date})"
            )

        record = {
            "grievance_id": grievance_id,
            "complaint_text": _parse_required_text(raw.get("complaint_text"), "complaint_text", ctx, errors),
            "category_id": cat_id,
            "category": _parse_required_text(raw.get("category"), "category", ctx, errors),
            "subcategory": _parse_required_text(raw.get("subcategory"), "subcategory", ctx, errors),
            "department_id": dept_id,
            "broad_location_taluka": _parse_required_text(
                raw.get("broad_location_taluka"), "broad_location_taluka", ctx, errors
            ),
            "broad_location_locality": _parse_required_text(
                raw.get("broad_location_locality"), "broad_location_locality", ctx, errors
            ),
            "submission_date": sub_date,
            "resolution_date": res_date,
            "status": _parse_required_text(raw.get("status"), "status", ctx, errors),
            "resolution_text": _parse_optional_text(raw.get("resolution_text")),
            "citizen_feedback": _parse_required_text(raw.get("citizen_feedback"), "citizen_feedback", ctx, errors),
            "priority": _parse_required_text(raw.get("priority"), "priority", ctx, errors),
            "sla_days": _parse_positive_int(raw.get("sla_days"), "sla_days", ctx, errors),
            "sensitive": _parse_bool(raw.get("sensitive"), "sensitive", ctx, errors),
            "identity_hiding": _parse_bool(raw.get("identity_hiding"), "identity_hiding", ctx, errors),
            "resolution_actor": _parse_required_text(raw.get("resolution_actor"), "resolution_actor", ctx, errors),
            "ai_auto_closed": _parse_bool(raw.get("ai_auto_closed"), "ai_auto_closed", ctx, errors),
            "data_origin": _parse_required_text(raw.get("data_origin"), "data_origin", ctx, errors),
        }
        parsed_rows.append(record)

    return parsed_rows


def validate_datasets(dataset_dir: Path) -> ValidatedDatasets:
    """Validate all three CSV files in memory before any database write."""
    errors: list[str] = []
    departments, department_ids = _validate_departments(dataset_dir / DEPARTMENT_FILENAME, errors)
    categories, category_ids = _validate_categories(
        dataset_dir / CATEGORY_FILENAME, department_ids, errors
    )
    history = _validate_history(
        dataset_dir / HISTORY_FILENAME, category_ids, department_ids, errors
    )

    if errors:
        raise DatasetValidationError(errors)

    return ValidatedDatasets(
        departments=departments,
        categories=categories,
        history=history,
    )
