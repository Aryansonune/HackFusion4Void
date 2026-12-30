"""Deterministic UTF-8/BOM CSV parser and header/type validator for Extension 1 policy files."""

import csv
import io
import re
from dataclasses import dataclass

from app.schemas.policy import PolicyValidationErrorItem

DEPARTMENT_FILE = "department_directory.csv"
FIELDS_FILE = "fields.csv"
CATEGORY_FILE = "grievance_category_master.csv"
LOCAL_RULES_FILE = "local_rules.csv"

DEPARTMENT_REQUIRED_COLS: tuple[str, ...] = (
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

FIELDS_REQUIRED_COLS: tuple[str, ...] = (
    "field_id",
    "prompt",
    "type",
    "constraint",
)

CATEGORY_BASE_REQUIRED_COLS: tuple[str, ...] = (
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

CATEGORY_OPTIONAL_COLS: tuple[str, ...] = (
    "required_fields",
    "evidence_mode",
    "escalation_hours",
)

LOCAL_RULES_REQUIRED_COLS: tuple[str, ...] = (
    "category_id",
    "taluka",
    "department_id",
    "sla_days",
    "require_review",
)

_VERSION_CODE_RE = re.compile(r"^V([1-9]\d*)$")


@dataclass(frozen=True)
class ParsedCsvTable:
    """Parsed CSV table with original 1-based CSV row numbers."""

    file_name: str
    headers: tuple[str, ...]
    rows: list[tuple[int, dict[str, str]]]


def normalize_version_code(version_code: str) -> str:
    """Validate and normalize policy version code (e.g. V1, V2, V3, V4)."""
    cleaned = version_code.strip().upper()
    if not _VERSION_CODE_RE.match(cleaned):
        raise ValueError(f"Invalid version_code '{version_code}'. Expected format like V2, V3, V4.")
    return cleaned


def version_number(version_code: str) -> int:
    """Return numeric version component for version-aware schema rules."""
    m = _VERSION_CODE_RE.match(version_code.strip().upper())
    if not m:
        raise ValueError(f"Invalid version_code '{version_code}'.")
    return int(m.group(1))


def parse_csv_bytes(
    *,
    file_name: str,
    raw_bytes: bytes,
    required_cols: tuple[str, ...],
    allowed_cols: tuple[str, ...] | None = None,
) -> tuple[ParsedCsvTable | None, list[PolicyValidationErrorItem]]:
    """Decode UTF-8/UTF-8-BOM CSV bytes and validate header names strictly."""
    errors: list[PolicyValidationErrorItem] = []
    if not raw_bytes:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                error_code="EMPTY_FILE",
                message=f"{file_name} is empty.",
            )
        )
        return None, errors

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                error_code="INVALID_ENCODING",
                message=f"{file_name} must be valid UTF-8 (with or without BOM).",
            )
        )
        return None, errors

    reader = csv.reader(io.StringIO(text, newline=""))
    raw_header = next(reader, None)
    if not raw_header:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                error_code="MISSING_HEADER",
                message=f"{file_name} is missing a CSV header row.",
            )
        )
        return None, errors

    headers = [h.strip() for h in raw_header]
    if len(headers) != len(set(headers)):
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=1,
                error_code="DUPLICATE_COLUMN",
                message=f"{file_name} contains duplicate header columns.",
            )
        )
        return None, errors

    header_set = set(headers)
    missing = [col for col in required_cols if col not in header_set]
    if missing:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=1,
                field_name=missing[0],
                error_code="MISSING_REQUIRED_COLUMN",
                message=f"{file_name} is missing required columns: {', '.join(missing)}.",
            )
        )

    permitted = set(allowed_cols if allowed_cols is not None else required_cols)
    unknown = [col for col in headers if col not in permitted]
    if unknown:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=1,
                field_name=unknown[0],
                error_code="UNKNOWN_COLUMN",
                message=f"{file_name} contains unknown columns: {', '.join(unknown)}.",
            )
        )

    if errors:
        return None, errors

    rows: list[tuple[int, dict[str, str]]] = []
    for row_num, values in enumerate(reader, start=2):
        if not values or all(v.strip() == "" for v in values):
            continue
        if len(values) != len(headers):
            errors.append(
                PolicyValidationErrorItem(
                    file_name=file_name,
                    row_number=row_num,
                    error_code="MALFORMED_ROW",
                    message=(
                        f"{file_name} row {row_num} has {len(values)} columns; expected {len(headers)}."
                    ),
                )
            )
            continue
        row_dict = {headers[i]: values[i] for i in range(len(headers))}
        rows.append((row_num, row_dict))

    if errors:
        return None, errors

    return ParsedCsvTable(file_name=file_name, headers=tuple(headers), rows=rows), []


def parse_csv_bool(
    raw_value: str,
    *,
    file_name: str,
    row_number: int,
    record_id: str | None,
    field_name: str,
    errors: list[PolicyValidationErrorItem],
) -> bool | None:
    """Strictly parse CSV booleans ('True' or 'False')."""
    cleaned = raw_value.strip()
    if cleaned == "True":
        return True
    if cleaned == "False":
        return False
    errors.append(
        PolicyValidationErrorItem(
            file_name=file_name,
            row_number=row_number,
            record_id=record_id,
            field_name=field_name,
            error_code="INVALID_BOOLEAN",
            message=f"Expected 'True' or 'False' for {field_name}, got '{cleaned}'.",
        )
    )
    return None


def parse_positive_int(
    raw_value: str,
    *,
    file_name: str,
    row_number: int,
    record_id: str | None,
    field_name: str,
    errors: list[PolicyValidationErrorItem],
) -> int | None:
    """Strictly parse a positive integer string (> 0)."""
    cleaned = raw_value.strip()
    if not re.fullmatch(r"-?\d+", cleaned):
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=row_number,
                record_id=record_id,
                field_name=field_name,
                error_code="INVALID_INTEGER",
                message=f"Expected integer for {field_name}, got '{cleaned}'.",
            )
        )
        return None
    val = int(cleaned)
    if val <= 0:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=row_number,
                record_id=record_id,
                field_name=field_name,
                error_code="NONPOSITIVE_SLA" if "sla" in field_name else "NONPOSITIVE_INTEGER",
                message=f"{field_name} must be > 0, got {val}.",
            )
        )
        return None
    return val
