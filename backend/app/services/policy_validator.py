"""Deterministic record-level, cross-record, and safety validator for Extension 1 snapshots."""

from dataclasses import dataclass
import re

from app.schemas.policy import PolicyValidationErrorItem
from app.services.policy_csv_parser import (
    CATEGORY_BASE_REQUIRED_COLS,
    CATEGORY_FILE,
    CATEGORY_OPTIONAL_COLS,
    DEPARTMENT_FILE,
    DEPARTMENT_REQUIRED_COLS,
    FIELDS_FILE,
    FIELDS_REQUIRED_COLS,
    LOCAL_RULES_FILE,
    LOCAL_RULES_REQUIRED_COLS,
    ParsedCsvTable,
    parse_csv_bool,
    parse_csv_bytes,
    parse_positive_int,
    version_number,
)

VALID_FIELD_TYPES = frozenset({"text", "integer", "boolean", "enum"})
VALID_PRIORITIES = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})
VALID_EVIDENCE_MODES = frozenset({"before_after", "officer_note"})
_INT_RANGE_RE = re.compile(r"^(\d+)\.\.(\d+)$")
_ESCALATION_RE = re.compile(r"^(\d+)\|(\d+)$")


@dataclass(frozen=True)
class ValidatedDepartmentRow:
    department_id: str
    department_name: str
    service_scope: str
    jurisdiction_type: str
    jurisdiction_mapping: str
    contact_email_demo: str
    contact_channel: str
    mock_webhook_id: str
    is_real_contact: bool
    notes: str


@dataclass(frozen=True)
class ValidatedFieldRow:
    field_id: str
    prompt: str
    field_type: str
    constraint_expr: str


@dataclass(frozen=True)
class ValidatedCategoryRow:
    category_id: str
    category: str
    subcategory: str
    responsible_department_id: str
    responsible_department: str
    default_assignee: str
    sla_days: int
    sensitive: bool
    identity_hiding: bool
    default_priority: str
    auto_resolution_allowed: bool
    policy_note: str
    required_fields: str
    evidence_mode: str | None
    escalation_hours: str | None


@dataclass(frozen=True)
class ValidatedLocalRuleRow:
    category_id: str
    taluka: str
    department_id: str
    sla_days: int
    require_review: bool


@dataclass(frozen=True)
class ValidatedPolicySnapshot:
    version_code: str
    departments: list[ValidatedDepartmentRow]
    fields: list[ValidatedFieldRow]
    categories: list[ValidatedCategoryRow]
    local_rules: list[ValidatedLocalRuleRow]


def _require_non_empty(
    raw_value: str,
    *,
    file_name: str,
    row_number: int,
    record_id: str | None,
    field_name: str,
    errors: list[PolicyValidationErrorItem],
) -> str:
    cleaned = raw_value.strip()
    if not cleaned:
        errors.append(
            PolicyValidationErrorItem(
                file_name=file_name,
                row_number=row_number,
                record_id=record_id,
                field_name=field_name,
                error_code="MISSING_REQUIRED_VALUE",
                message=f"Required value for {field_name} is missing.",
            )
        )
    return cleaned


def _validate_departments(
    table: ParsedCsvTable,
    errors: list[PolicyValidationErrorItem],
) -> tuple[list[ValidatedDepartmentRow], set[str]]:
    out: list[ValidatedDepartmentRow] = []
    seen_ids: set[str] = set()
    for row_num, row in table.rows:
        dept_id = _require_non_empty(
            row["department_id"],
            file_name=DEPARTMENT_FILE,
            row_number=row_num,
            record_id=None,
            field_name="department_id",
            errors=errors,
        )
        if dept_id and dept_id in seen_ids:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=DEPARTMENT_FILE,
                    row_number=row_num,
                    record_id=dept_id,
                    field_name="department_id",
                    error_code="DUPLICATE_DEPARTMENT_ID",
                    message=f"Duplicate department_id '{dept_id}'.",
                )
            )
            continue
        if dept_id:
            seen_ids.add(dept_id)

        dept_name = _require_non_empty(
            row["department_name"],
            file_name=DEPARTMENT_FILE,
            row_number=row_num,
            record_id=dept_id or None,
            field_name="department_name",
            errors=errors,
        )
        is_real = parse_csv_bool(
            row["is_real_contact"],
            file_name=DEPARTMENT_FILE,
            row_number=row_num,
            record_id=dept_id or None,
            field_name="is_real_contact",
            errors=errors,
        )
        if is_real is None:
            continue

        out.append(
            ValidatedDepartmentRow(
                department_id=dept_id,
                department_name=dept_name,
                service_scope=row["service_scope"].strip(),
                jurisdiction_type=row["jurisdiction_type"].strip(),
                jurisdiction_mapping=row["jurisdiction_mapping"].strip(),
                contact_email_demo=row["contact_email_demo"].strip(),
                contact_channel=row["contact_channel"].strip(),
                mock_webhook_id=row["mock_webhook_id"].strip(),
                is_real_contact=is_real,
                notes=row["notes"].strip(),
            )
        )
    return out, seen_ids


def _validate_fields(
    table: ParsedCsvTable,
    errors: list[PolicyValidationErrorItem],
) -> tuple[list[ValidatedFieldRow], set[str]]:
    out: list[ValidatedFieldRow] = []
    seen_ids: set[str] = set()
    for row_num, row in table.rows:
        field_id = _require_non_empty(
            row["field_id"],
            file_name=FIELDS_FILE,
            row_number=row_num,
            record_id=None,
            field_name="field_id",
            errors=errors,
        )
        if field_id and field_id in seen_ids:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=FIELDS_FILE,
                    row_number=row_num,
                    record_id=field_id,
                    field_name="field_id",
                    error_code="DUPLICATE_FIELD_ID",
                    message=f"Duplicate field_id '{field_id}'.",
                )
            )
            continue
        if field_id:
            seen_ids.add(field_id)

        prompt = _require_non_empty(
            row["prompt"],
            file_name=FIELDS_FILE,
            row_number=row_num,
            record_id=field_id or None,
            field_name="prompt",
            errors=errors,
        )
        ftype = row["type"].strip()
        if ftype not in VALID_FIELD_TYPES:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=FIELDS_FILE,
                    row_number=row_num,
                    record_id=field_id or None,
                    field_name="type",
                    error_code="INVALID_FIELD_TYPE",
                    message=f"Unsupported field type '{ftype}'.",
                )
            )
            continue

        constraint = row["constraint"].strip()
        if ftype in {"text", "boolean"} and constraint:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=FIELDS_FILE,
                    row_number=row_num,
                    record_id=field_id or None,
                    field_name="constraint",
                    error_code="INVALID_FIELD_CONSTRAINT",
                    message=f"Field '{field_id}' of type '{ftype}' must not define a constraint.",
                )
            )
            continue
        if ftype == "integer":
            m = _INT_RANGE_RE.match(constraint)
            if not m or int(m.group(1)) > int(m.group(2)):
                errors.append(
                    PolicyValidationErrorItem(
                        file_name=FIELDS_FILE,
                        row_number=row_num,
                        record_id=field_id or None,
                        field_name="constraint",
                        error_code="INVALID_INTEGER_RANGE",
                        message=f"Invalid integer range '{constraint}' for field '{field_id}'.",
                    )
                )
                continue
        if ftype == "enum":
            choices = [c.strip() for c in constraint.split("|") if c.strip()]
            if len(choices) < 2 or len(choices) != len(set(choices)):
                errors.append(
                    PolicyValidationErrorItem(
                        file_name=FIELDS_FILE,
                        row_number=row_num,
                        record_id=field_id or None,
                        field_name="constraint",
                        error_code="INVALID_ENUM_DEFINITION",
                        message=f"Enum field '{field_id}' must define >= 2 unique choices separated by '|'.",
                    )
                )
                continue

        out.append(
            ValidatedFieldRow(
                field_id=field_id,
                prompt=prompt,
                field_type=ftype,
                constraint_expr=constraint,
            )
        )
    return out, seen_ids


def _validate_categories(
    table: ParsedCsvTable,
    *,
    version_num: int,
    dept_ids: set[str],
    field_ids: set[str],
    errors: list[PolicyValidationErrorItem],
) -> tuple[list[ValidatedCategoryRow], dict[str, ValidatedCategoryRow]]:
    out: list[ValidatedCategoryRow] = []
    by_id: dict[str, ValidatedCategoryRow] = {}
    for row_num, row in table.rows:
        cat_id = _require_non_empty(
            row["category_id"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=None,
            field_name="category_id",
            errors=errors,
        )
        if cat_id and cat_id in by_id:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id,
                    field_name="category_id",
                    error_code="DUPLICATE_CATEGORY_ID",
                    message=f"Duplicate category_id '{cat_id}' in {CATEGORY_FILE}.",
                )
            )
            continue

        dept_id = _require_non_empty(
            row["responsible_department_id"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="responsible_department_id",
            errors=errors,
        )
        if dept_id and dept_id not in dept_ids:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id or None,
                    field_name="responsible_department_id",
                    error_code="UNKNOWN_DEPARTMENT",
                    message=f"Category '{cat_id}' references unknown department '{dept_id}'.",
                )
            )

        sla_days = parse_positive_int(
            row["sla_days"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="sla_days",
            errors=errors,
        )
        sensitive = parse_csv_bool(
            row["sensitive"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="sensitive",
            errors=errors,
        )
        identity_hiding = parse_csv_bool(
            row["identity_hiding"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="identity_hiding",
            errors=errors,
        )
        auto_res = parse_csv_bool(
            row["auto_resolution_allowed"],
            file_name=CATEGORY_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="auto_resolution_allowed",
            errors=errors,
        )

        prio = row["default_priority"].strip()
        if prio not in VALID_PRIORITIES:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id or None,
                    field_name="default_priority",
                    error_code="INVALID_PRIORITY",
                    message=f"Invalid default_priority '{prio}' for category '{cat_id}'.",
                )
            )

        # Protected-category safeguard: sensitive OR identity_hiding MUST NOT allow auto_resolution_allowed
        if sensitive is not None and identity_hiding is not None and auto_res is not None:
            if (sensitive or identity_hiding) and auto_res:
                errors.append(
                    PolicyValidationErrorItem(
                        file_name=CATEGORY_FILE,
                        row_number=row_num,
                        record_id=cat_id or None,
                        field_name="auto_resolution_allowed",
                        error_code="UNSAFE_PROTECTED_CLOSURE",
                        message=(
                            f"Category '{cat_id}' is protected (sensitive/identity_hiding) "
                            "and cannot set auto_resolution_allowed=True."
                        ),
                    )
                )

        req_fields_raw = row.get("required_fields", "").strip()
        if req_fields_raw:
            for fid in [f.strip() for f in req_fields_raw.split("|") if f.strip()]:
                if fid not in field_ids:
                    errors.append(
                        PolicyValidationErrorItem(
                            file_name=CATEGORY_FILE,
                            row_number=row_num,
                            record_id=cat_id or None,
                            field_name="required_fields",
                            error_code="UNKNOWN_FIELD",
                            message=f"Category '{cat_id}' requires undeclared field '{fid}'.",
                        )
                    )

        ev_mode_raw = row.get("evidence_mode", "").strip()
        ev_mode: str | None = ev_mode_raw if ev_mode_raw else None
        if version_num >= 3 and ev_mode is None:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id or None,
                    field_name="evidence_mode",
                    error_code="MISSING_EVIDENCE_MODE",
                    message=f"Category '{cat_id}' must specify evidence_mode for V{version_num}.",
                )
            )
        elif ev_mode is not None and ev_mode not in VALID_EVIDENCE_MODES:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id or None,
                    field_name="evidence_mode",
                    error_code="INVALID_EVIDENCE_MODE",
                    message=f"Invalid evidence_mode '{ev_mode}' for category '{cat_id}'.",
                )
            )

        esc_raw = row.get("escalation_hours", "").strip()
        esc_hours: str | None = esc_raw if esc_raw else None
        if version_num >= 4 and esc_hours is None:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=CATEGORY_FILE,
                    row_number=row_num,
                    record_id=cat_id or None,
                    field_name="escalation_hours",
                    error_code="MISSING_ESCALATION_HOURS",
                    message=f"Category '{cat_id}' must specify escalation_hours for V{version_num}.",
                )
            )
        elif esc_hours is not None:
            m = _ESCALATION_RE.match(esc_hours)
            if not m or int(m.group(1)) <= 0 or int(m.group(2)) <= 0:
                errors.append(
                    PolicyValidationErrorItem(
                        file_name=CATEGORY_FILE,
                        row_number=row_num,
                        record_id=cat_id or None,
                        field_name="escalation_hours",
                        error_code="INVALID_ESCALATION_HOURS",
                        message=f"Invalid escalation_hours '{esc_hours}' for category '{cat_id}'.",
                    )
                )

        if (
            cat_id
            and sla_days is not None
            and sensitive is not None
            and identity_hiding is not None
            and auto_res is not None
        ):
            item = ValidatedCategoryRow(
                category_id=cat_id,
                category=row["category"].strip(),
                subcategory=row["subcategory"].strip(),
                responsible_department_id=dept_id,
                responsible_department=row["responsible_department"].strip(),
                default_assignee=row["default_assignee"].strip(),
                sla_days=sla_days,
                sensitive=sensitive,
                identity_hiding=identity_hiding,
                default_priority=prio,
                auto_resolution_allowed=auto_res,
                policy_note=row["policy_note"].strip(),
                required_fields=req_fields_raw,
                evidence_mode=ev_mode,
                escalation_hours=esc_hours,
            )
            out.append(item)
            by_id[cat_id] = item
    return out, by_id


def _validate_local_rules(
    table: ParsedCsvTable,
    *,
    cat_by_id: dict[str, ValidatedCategoryRow],
    dept_ids: set[str],
    errors: list[PolicyValidationErrorItem],
) -> list[ValidatedLocalRuleRow]:
    out: list[ValidatedLocalRuleRow] = []
    seen_pairs: set[tuple[str, str]] = set()
    for row_num, row in table.rows:
        cat_id = _require_non_empty(
            row["category_id"],
            file_name=LOCAL_RULES_FILE,
            row_number=row_num,
            record_id=None,
            field_name="category_id",
            errors=errors,
        )
        taluka = _require_non_empty(
            row["taluka"],
            file_name=LOCAL_RULES_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="taluka",
            errors=errors,
        )
        dept_id = _require_non_empty(
            row["department_id"],
            file_name=LOCAL_RULES_FILE,
            row_number=row_num,
            record_id=cat_id or None,
            field_name="department_id",
            errors=errors,
        )

        if cat_id and cat_id not in cat_by_id:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=LOCAL_RULES_FILE,
                    row_number=row_num,
                    record_id=f"{cat_id}:{taluka}",
                    field_name="category_id",
                    error_code="UNKNOWN_CATEGORY",
                    message=f"Local rule references unknown category_id '{cat_id}'.",
                )
            )
        if dept_id and dept_id not in dept_ids:
            errors.append(
                PolicyValidationErrorItem(
                    file_name=LOCAL_RULES_FILE,
                    row_number=row_num,
                    record_id=f"{cat_id}:{taluka}",
                    field_name="department_id",
                    error_code="UNKNOWN_DEPARTMENT",
                    message=f"Local rule references unknown department_id '{dept_id}'.",
                )
            )

        pair = (cat_id, taluka)
        if cat_id and taluka:
            if pair in seen_pairs:
                errors.append(
                    PolicyValidationErrorItem(
                        file_name=LOCAL_RULES_FILE,
                        row_number=row_num,
                        record_id=f"{cat_id}:{taluka}",
                        field_name="taluka",
                        error_code="DUPLICATE_LOCAL_RULE",
                        message=f"Duplicate local rule for ({cat_id}, {taluka}).",
                    )
                )
                continue
            seen_pairs.add(pair)

        sla_days = parse_positive_int(
            row["sla_days"],
            file_name=LOCAL_RULES_FILE,
            row_number=row_num,
            record_id=f"{cat_id}:{taluka}",
            field_name="sla_days",
            errors=errors,
        )
        req_review = parse_csv_bool(
            row["require_review"],
            file_name=LOCAL_RULES_FILE,
            row_number=row_num,
            record_id=f"{cat_id}:{taluka}",
            field_name="require_review",
            errors=errors,
        )
        if sla_days is not None and req_review is not None:
            out.append(
                ValidatedLocalRuleRow(
                    category_id=cat_id,
                    taluka=taluka,
                    department_id=dept_id,
                    sla_days=sla_days,
                    require_review=req_review,
                )
            )
    return out


def validate_policy_snapshot_bytes(
    *,
    version_code: str,
    department_directory_bytes: bytes,
    fields_bytes: bytes,
    category_master_bytes: bytes,
    local_rules_bytes: bytes,
) -> tuple[ValidatedPolicySnapshot | None, list[PolicyValidationErrorItem]]:
    """Parse and strictly validate all 4 policy snapshot CSV files together."""
    errors: list[PolicyValidationErrorItem] = []
    v_num = version_number(version_code)

    cat_required = list(CATEGORY_BASE_REQUIRED_COLS)
    if v_num >= 2:
        cat_required.append("required_fields")
    if v_num >= 3:
        cat_required.append("evidence_mode")
    if v_num >= 4:
        cat_required.append("escalation_hours")

    dept_tbl, dept_errs = parse_csv_bytes(
        file_name=DEPARTMENT_FILE,
        raw_bytes=department_directory_bytes,
        required_cols=DEPARTMENT_REQUIRED_COLS,
    )
    fields_tbl, field_errs = parse_csv_bytes(
        file_name=FIELDS_FILE,
        raw_bytes=fields_bytes,
        required_cols=FIELDS_REQUIRED_COLS,
    )
    cat_tbl, cat_errs = parse_csv_bytes(
        file_name=CATEGORY_FILE,
        raw_bytes=category_master_bytes,
        required_cols=tuple(cat_required),
        allowed_cols=CATEGORY_BASE_REQUIRED_COLS + CATEGORY_OPTIONAL_COLS,
    )
    lr_tbl, lr_errs = parse_csv_bytes(
        file_name=LOCAL_RULES_FILE,
        raw_bytes=local_rules_bytes,
        required_cols=LOCAL_RULES_REQUIRED_COLS,
    )
    errors.extend(dept_errs)
    errors.extend(field_errs)
    errors.extend(cat_errs)
    errors.extend(lr_errs)

    if dept_tbl is None or fields_tbl is None or cat_tbl is None or lr_tbl is None:
        return None, errors

    departments, dept_ids = _validate_departments(dept_tbl, errors)
    fields, field_ids = _validate_fields(fields_tbl, errors)
    categories, cat_by_id = _validate_categories(
        cat_tbl,
        version_num=v_num,
        dept_ids=dept_ids,
        field_ids=field_ids,
        errors=errors,
    )
    local_rules = _validate_local_rules(
        lr_tbl,
        cat_by_id=cat_by_id,
        dept_ids=dept_ids,
        errors=errors,
    )

    if errors:
        return None, errors

    return (
        ValidatedPolicySnapshot(
            version_code=version_code,
            departments=departments,
            fields=fields,
            categories=categories,
            local_rules=local_rules,
        ),
        [],
    )
