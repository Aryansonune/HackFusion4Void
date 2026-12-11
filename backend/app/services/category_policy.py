"""Authoritative Category Master policy reader and deterministic safety guards."""

from dataclasses import dataclass

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.models import GrievanceCategoryMaster


class CategoryNotFoundError(LookupError):
    """Raised when a requested category_id does not exist in grievance_category_master."""


class PolicyViolationError(RuntimeError):
    """Raised when an operation violates deterministic Category Master policy rules."""


@dataclass(frozen=True)
class CategoryPolicy:
    """Authoritative policy state derived from grievance_category_master."""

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
    requires_human_review: bool
    auto_close_allowed: bool
    routing_mode: str


def build_policy_from_record(record: GrievanceCategoryMaster) -> CategoryPolicy:
    """Construct deterministic policy outputs from a Category Master DB record."""
    is_protected = bool(record.sensitive or record.identity_hiding)
    auto_close_allowed = bool(record.auto_resolution_allowed) and (not is_protected)
    requires_human_review = is_protected or (not auto_close_allowed)
    routing_mode = "HUMAN_REVIEW_REQUIRED" if requires_human_review else "STANDARD_ELIGIBLE"

    return CategoryPolicy(
        category_id=record.category_id,
        category=record.category,
        subcategory=record.subcategory,
        responsible_department_id=record.responsible_department_id,
        responsible_department=record.responsible_department,
        default_assignee=record.default_assignee,
        sla_days=record.sla_days,
        sensitive=bool(record.sensitive),
        identity_hiding=bool(record.identity_hiding),
        default_priority=record.default_priority,
        auto_resolution_allowed=bool(record.auto_resolution_allowed),
        policy_note=record.policy_note,
        requires_human_review=requires_human_review,
        auto_close_allowed=auto_close_allowed,
        routing_mode=routing_mode,
    )


def get_category_policy(session: Session, category_id: str) -> CategoryPolicy:
    """Fetch authoritative policy flags for `category_id` from grievance_category_master."""
    record = session.get(GrievanceCategoryMaster, category_id)
    if record is None:
        raise CategoryNotFoundError(f"Category '{category_id}' not found in grievance_category_master.")
    return build_policy_from_record(record)


def list_protected_categories(session: Session) -> list[CategoryPolicy]:
    """Return all Category Master rows where sensitive OR identity_hiding is enabled."""
    stmt = (
        select(GrievanceCategoryMaster)
        .where(
            or_(
                GrievanceCategoryMaster.sensitive.is_(True),
                GrievanceCategoryMaster.identity_hiding.is_(True),
            )
        )
        .order_by(GrievanceCategoryMaster.category_id)
    )
    records = session.scalars(stmt).all()
    return [build_policy_from_record(record) for record in records]


def requires_human_review_clause(required: bool = True) -> ColumnElement[bool]:
    """Return the authoritative SQL predicate matching `build_policy_from_record().requires_human_review`."""
    clause = or_(
        GrievanceCategoryMaster.sensitive.is_(True),
        GrievanceCategoryMaster.identity_hiding.is_(True),
        GrievanceCategoryMaster.auto_resolution_allowed.is_(False),
    )
    return clause if required else ~clause


def assert_auto_close_permitted(policy: CategoryPolicy) -> None:
    """Enforce deterministically that sensitive or identity_hiding cases are never auto-closed."""
    if policy.sensitive or policy.identity_hiding or not policy.auto_close_allowed:
        raise PolicyViolationError(
            f"Automatic closure prohibited for category '{policy.category_id}': "
            f"sensitive={policy.sensitive}, identity_hiding={policy.identity_hiding}, "
            f"auto_close_allowed={policy.auto_close_allowed}."
        )
