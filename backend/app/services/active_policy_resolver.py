"""Centralized runtime policy resolver (no stale process-level cache)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.policy_version import (
    PolicyCategory,
    PolicyDepartment,
    PolicyField,
    PolicyLocalRule,
    PolicyVersion,
    PolicyVersionStatus,
)


class ActivePolicyNotFoundError(RuntimeError):
    """Raised when no GLOBAL ACTIVE policy snapshot exists in the database."""


class PolicyCategoryResolutionError(LookupError):
    """Raised when a category_id cannot be resolved in the target policy snapshot."""


@dataclass(frozen=True)
class EffectiveCategoryResolution:
    """Resolved runtime policy for a (category_id, taluka) under a policy version."""

    version_id: str
    version_code: str
    category_id: str
    category: str
    subcategory: str
    department_id: str
    department_name: str
    default_assignee: str
    sla_days: int
    sensitive: bool
    identity_hiding: bool
    default_priority: str
    auto_resolution_allowed: bool
    requires_human_review: bool
    auto_close_allowed: bool
    required_fields: list[str]
    evidence_mode: str | None
    escalation_hours: str | None
    local_rule_applied: bool


def get_active_policy_version(db: Session, *, policy_scope: str = "GLOBAL") -> PolicyVersion:
    """Fetch the current ACTIVE PolicyVersion directly from the database."""
    ver = db.scalar(
        select(PolicyVersion).where(
            PolicyVersion.policy_scope == policy_scope,
            PolicyVersion.status == PolicyVersionStatus.ACTIVE.value,
        )
    )
    if ver is None:
        raise ActivePolicyNotFoundError(
            f"No ACTIVE policy snapshot found for scope '{policy_scope}'."
        )
    return ver


def list_active_fields(db: Session, *, version: PolicyVersion | None = None) -> list[PolicyField]:
    """Return all PolicyField definitions for the active (or specified) policy version."""
    ver = version or get_active_policy_version(db)
    return list(
        db.scalars(
            select(PolicyField)
            .where(PolicyField.policy_version_id == ver.version_id)
            .order_by(PolicyField.field_id.asc())
        ).all()
    )


def resolve_effective_policy_for_category(
    db: Session,
    *,
    category_id: str,
    taluka: str | None = None,
    version: PolicyVersion | None = None,
) -> EffectiveCategoryResolution:
    """Resolve effective department, SLA, review flags, and fields for (category_id, taluka)."""
    ver = version or get_active_policy_version(db)
    cat = db.scalar(
        select(PolicyCategory).where(
            PolicyCategory.policy_version_id == ver.version_id,
            PolicyCategory.category_id == category_id,
        )
    )
    if cat is None:
        raise PolicyCategoryResolutionError(
            f"Category '{category_id}' not found in policy version '{ver.version_code}'."
        )

    dept_id = cat.responsible_department_id
    dept_name = cat.responsible_department
    sla_days = int(cat.sla_days)
    is_protected = bool(cat.sensitive or cat.identity_hiding)
    auto_close_allowed = bool(cat.auto_resolution_allowed) and (not is_protected)
    requires_human_review = is_protected or (not auto_close_allowed)
    local_rule_applied = False

    cleaned_taluka = taluka.strip() if taluka else ""
    if cleaned_taluka:
        local_rule = db.scalar(
            select(PolicyLocalRule).where(
                PolicyLocalRule.policy_version_id == ver.version_id,
                PolicyLocalRule.category_id == category_id,
                PolicyLocalRule.taluka == cleaned_taluka,
            )
        )
        if local_rule is not None:
            local_rule_applied = True
            dept_id = local_rule.department_id
            sla_days = int(local_rule.sla_days)
            # Local rule require_review=True adds review; False never weakens master protections.
            requires_human_review = requires_human_review or bool(local_rule.require_review)
            dept_row = db.scalar(
                select(PolicyDepartment).where(
                    PolicyDepartment.policy_version_id == ver.version_id,
                    PolicyDepartment.department_id == dept_id,
                )
            )
            if dept_row is not None:
                dept_name = dept_row.department_name

    req_fields = [f.strip() for f in (cat.required_fields or "").split("|") if f.strip()]
    return EffectiveCategoryResolution(
        version_id=ver.version_id,
        version_code=ver.version_code,
        category_id=cat.category_id,
        category=cat.category,
        subcategory=cat.subcategory,
        department_id=dept_id,
        department_name=dept_name,
        default_assignee=cat.default_assignee,
        sla_days=sla_days,
        sensitive=bool(cat.sensitive),
        identity_hiding=bool(cat.identity_hiding),
        default_priority=cat.default_priority,
        auto_resolution_allowed=bool(cat.auto_resolution_allowed),
        requires_human_review=requires_human_review,
        auto_close_allowed=auto_close_allowed,
        required_fields=req_fields,
        evidence_mode=cat.evidence_mode,
        escalation_hours=cat.escalation_hours,
        local_rule_applied=local_rule_applied,
    )
