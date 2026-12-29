"""Deterministic dynamic field validator driven by active PolicyField definitions."""

from dataclasses import dataclass
import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.policy_version import PolicyField, PolicyVersion
from app.services.active_policy_resolver import EffectiveCategoryResolution, list_active_fields

_INT_RANGE_RE = re.compile(r"^(\d+)\.\.(\d+)$")


@dataclass(frozen=True)
class FieldValidationIssue:
    field_id: str
    prompt: str | None
    error_code: str
    message: str


@dataclass(frozen=True)
class DynamicFieldValidationResult:
    valid: bool
    missing_fields: list[dict[str, str]]
    errors: list[FieldValidationIssue]
    normalized_answers: dict[str, Any]


def _validate_single_value(
    field: PolicyField,
    value: Any,
) -> tuple[Any, FieldValidationIssue | None]:
    ftype = field.field_type
    constraint = (field.constraint_expr or "").strip()

    if ftype == "text":
        if not isinstance(value, str) or not value.strip():
            return None, FieldValidationIssue(
                field_id=field.field_id,
                prompt=field.prompt,
                error_code="INVALID_TEXT",
                message=f"Field '{field.field_id}' must be a non-empty text string.",
            )
        return value.strip(), None

    if ftype == "boolean":
        if not isinstance(value, bool):
            return None, FieldValidationIssue(
                field_id=field.field_id,
                prompt=field.prompt,
                error_code="INVALID_BOOLEAN",
                message=f"Field '{field.field_id}' must be a strict JSON boolean (true or false).",
            )
        return value, None

    if ftype == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return None, FieldValidationIssue(
                field_id=field.field_id,
                prompt=field.prompt,
                error_code="INVALID_INTEGER",
                message=f"Field '{field.field_id}' must be a whole JSON integer.",
            )
        m = _INT_RANGE_RE.match(constraint)
        if m:
            low, high = int(m.group(1)), int(m.group(2))
            if value < low or value > high:
                return None, FieldValidationIssue(
                    field_id=field.field_id,
                    prompt=field.prompt,
                    error_code="INTEGER_OUT_OF_RANGE",
                    message=f"Field '{field.field_id}' must be between {low} and {high}.",
                )
        return value, None

    if ftype == "enum":
        choices = [c.strip() for c in constraint.split("|") if c.strip()]
        if not isinstance(value, str) or value not in choices:
            return None, FieldValidationIssue(
                field_id=field.field_id,
                prompt=field.prompt,
                error_code="INVALID_ENUM",
                message=(
                    f"Field '{field.field_id}' must be one of: {', '.join(choices)}."
                ),
            )
        return value, None

    return None, FieldValidationIssue(
        field_id=field.field_id,
        prompt=field.prompt,
        error_code="UNSUPPORTED_FIELD_TYPE",
        message=f"Unsupported field type '{ftype}'.",
    )


def parse_answers_json_input(raw_answers: dict[str, Any] | str | None) -> dict[str, Any]:
    """Parse raw answers_json (dict or JSON string) safely without string splitting."""
    if raw_answers is None:
        return {}
    if isinstance(raw_answers, dict):
        return dict(raw_answers)
    if isinstance(raw_answers, str):
        cleaned = raw_answers.strip()
        if not cleaned:
            return {}
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("answers_json must decode to a JSON object.")
        return parsed
    raise ValueError("answers_json must be a JSON object.")


def validate_answers_against_active_policy(
    db: Session,
    *,
    version: PolicyVersion,
    resolution: EffectiveCategoryResolution,
    raw_answers: dict[str, Any] | str | None,
) -> DynamicFieldValidationResult:
    """Validate citizen answers against the active policy's declared fields and required_fields."""
    try:
        answers = parse_answers_json_input(raw_answers)
    except (ValueError, json.JSONDecodeError) as exc:
        return DynamicFieldValidationResult(
            valid=False,
            missing_fields=[],
            errors=[
                FieldValidationIssue(
                    field_id="answers_json",
                    prompt=None,
                    error_code="INVALID_ANSWERS_JSON",
                    message=str(exc),
                )
            ],
            normalized_answers={},
        )

    declared_fields = {f.field_id: f for f in list_active_fields(db, version=version)}
    errors: list[FieldValidationIssue] = []
    missing_fields: list[dict[str, str]] = []
    normalized: dict[str, Any] = {}

    # Reject unknown fields not declared in the active policy
    for key in answers:
        if key not in declared_fields:
            errors.append(
                FieldValidationIssue(
                    field_id=key,
                    prompt=None,
                    error_code="UNKNOWN_FIELD",
                    message=f"Field '{key}' is not declared in active policy {version.version_code}.",
                )
            )

    # Check required fields
    for req_id in resolution.required_fields:
        field_def = declared_fields.get(req_id)
        if req_id not in answers or answers[req_id] is None:
            prompt = field_def.prompt if field_def else req_id
            missing_fields.append({"field_id": req_id, "prompt": prompt})
            errors.append(
                FieldValidationIssue(
                    field_id=req_id,
                    prompt=prompt,
                    error_code="MISSING_REQUIRED_FIELD",
                    message=f"Required field '{req_id}' ({prompt}) is missing.",
                )
            )

    # Validate all supplied declared fields (required or optional)
    for key, val in answers.items():
        field_def = declared_fields.get(key)
        if field_def is None or val is None:
            continue
        cleaned_val, err = _validate_single_value(field_def, val)
        if err is not None:
            errors.append(err)
        else:
            normalized[key] = cleaned_val

    return DynamicFieldValidationResult(
        valid=len(errors) == 0,
        missing_fields=missing_fields,
        errors=errors,
        normalized_answers=normalized,
    )
