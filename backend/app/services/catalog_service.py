"""Read-only catalog query service for Categories and Departments."""

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.category_master import GrievanceCategoryMaster
from app.models.department import DepartmentDirectory
from app.models.user import UserRole
from app.services.category_policy import (
    CategoryNotFoundError,
    CategoryPolicy,
    build_policy_from_record,
    get_category_policy,
    requires_human_review_clause,
)

MAX_MASTER_ID_LENGTH = 32


def _escape_like(value: str) -> str:
    """Escape SQL LIKE/ILIKE wildcard characters so user input matches literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_exact_id(raw_id: str, field_name: str) -> str:
    """Trim surrounding whitespace and validate length for exact case-sensitive ID lookup."""
    cleaned = raw_id.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must not be blank.",
        )
    if len(cleaned) > MAX_MASTER_ID_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must not exceed {MAX_MASTER_ID_LENGTH} characters.",
        )
    return cleaned


def _normalize_optional_filter(
    raw_value: str | None,
    field_name: str,
    *,
    allow_blank_as_none: bool = False,
) -> str | None:
    """Trim optional string query parameters and reject explicit blank non-search filters."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        if allow_blank_as_none:
            return None
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field_name} must not be blank.",
        )
    return cleaned


def list_categories(
    db: Session,
    *,
    caller_role: UserRole,
    category: str | None = None,
    responsible_department_id: str | None = None,
    sensitive: bool | None = None,
    identity_hiding: bool | None = None,
    requires_human_review: bool | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[GrievanceCategoryMaster, CategoryPolicy]], int]:
    """List Category Master records and authoritative derived policies with role-safe filtering."""
    if caller_role == UserRole.CITIZEN and (
        sensitive is not None or identity_hiding is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to filter by restricted policy fields.",
        )

    filters = []
    cleaned_category = _normalize_optional_filter(category, "category")
    if cleaned_category is not None:
        filters.append(func.lower(GrievanceCategoryMaster.category) == cleaned_category.lower())

    if responsible_department_id is not None:
        cleaned_dept_id = _normalize_exact_id(
            responsible_department_id,
            "responsible_department_id",
        )
        filters.append(GrievanceCategoryMaster.responsible_department_id == cleaned_dept_id)

    if sensitive is not None:
        filters.append(GrievanceCategoryMaster.sensitive.is_(sensitive))
    if identity_hiding is not None:
        filters.append(GrievanceCategoryMaster.identity_hiding.is_(identity_hiding))
    if requires_human_review is not None:
        filters.append(requires_human_review_clause(requires_human_review))

    cleaned_search = _normalize_optional_filter(
        search,
        "search",
        allow_blank_as_none=True,
    )
    if cleaned_search is not None:
        pattern = f"%{_escape_like(cleaned_search)}%"
        filters.append(
            or_(
                GrievanceCategoryMaster.category_id.ilike(pattern, escape="\\"),
                GrievanceCategoryMaster.category.ilike(pattern, escape="\\"),
                GrievanceCategoryMaster.subcategory.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        db.scalar(select(func.count(GrievanceCategoryMaster.category_id)).where(*filters)) or 0
    )
    records = list(
        db.scalars(
            select(GrievanceCategoryMaster)
            .where(*filters)
            .order_by(GrievanceCategoryMaster.category_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return [(record, build_policy_from_record(record)) for record in records], total


def get_category_detail(
    db: Session,
    *,
    category_id: str,
) -> tuple[GrievanceCategoryMaster, CategoryPolicy]:
    """Fetch a single Category Master record and its authoritative derived policy."""
    cleaned_id = _normalize_exact_id(category_id, "category_id")
    try:
        policy = get_category_policy(db, cleaned_id)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{cleaned_id}' not found.",
        ) from exc

    record = db.get(GrievanceCategoryMaster, cleaned_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category '{cleaned_id}' not found.",
        )
    return record, policy


def list_departments(
    db: Session,
    *,
    jurisdiction_type: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DepartmentDirectory], int]:
    """List Department Directory reference records with optional filtering and pagination."""
    filters = []
    cleaned_jurisdiction = _normalize_optional_filter(
        jurisdiction_type,
        "jurisdiction_type",
    )
    if cleaned_jurisdiction is not None:
        filters.append(
            func.lower(DepartmentDirectory.jurisdiction_type) == cleaned_jurisdiction.lower()
        )

    cleaned_search = _normalize_optional_filter(
        search,
        "search",
        allow_blank_as_none=True,
    )
    if cleaned_search is not None:
        pattern = f"%{_escape_like(cleaned_search)}%"
        filters.append(
            or_(
                DepartmentDirectory.department_id.ilike(pattern, escape="\\"),
                DepartmentDirectory.department_name.ilike(pattern, escape="\\"),
                DepartmentDirectory.service_scope.ilike(pattern, escape="\\"),
            )
        )

    total = int(
        db.scalar(select(func.count(DepartmentDirectory.department_id)).where(*filters)) or 0
    )
    items = list(
        db.scalars(
            select(DepartmentDirectory)
            .where(*filters)
            .order_by(DepartmentDirectory.department_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return items, total


def get_department_detail(
    db: Session,
    *,
    department_id: str,
) -> DepartmentDirectory:
    """Fetch a single Department Directory record by exact case-sensitive trimmed ID."""
    cleaned_id = _normalize_exact_id(department_id, "department_id")
    department = db.scalar(
        select(DepartmentDirectory).where(DepartmentDirectory.department_id == cleaned_id)
    )
    if department is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Department '{cleaned_id}' not found.",
        )
    return department
