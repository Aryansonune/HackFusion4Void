"""Domain services package (Phase 2: authoritative Category Master policy reader)."""

from app.services.category_policy import (
    CategoryNotFoundError,
    CategoryPolicy,
    PolicyViolationError,
    assert_auto_close_permitted,
    build_policy_from_record,
    get_category_policy,
    list_protected_categories,
    requires_human_review_clause,
)

__all__ = [
    "CategoryNotFoundError",
    "CategoryPolicy",
    "PolicyViolationError",
    "assert_auto_close_permitted",
    "build_policy_from_record",
    "get_category_policy",
    "list_protected_categories",
    "requires_human_review_clause",
]
