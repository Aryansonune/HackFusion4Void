"""Read-only API endpoints for the authoritative Grievance Category Master."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.catalog import (
    CategoryListResponse,
    CategoryProjectedResponse,
    project_category_for_role,
)
from app.services.catalog_service import get_category_detail, list_categories

router = APIRouter(prefix="/api/v1/categories", tags=["categories"])


@router.get("", response_model=CategoryListResponse)
def list_categories_endpoint(
    category: str | None = Query(default=None, max_length=128),
    responsible_department_id: str | None = Query(default=None, max_length=64),
    sensitive: bool | None = Query(default=None),
    identity_hiding: bool | None = Query(default=None),
    requires_human_review: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> CategoryListResponse:
    """List Category Master entries projected strictly for the caller's role."""
    caller_role = UserRole(current_user.role)
    rows, total = list_categories(
        db,
        caller_role=caller_role,
        category=category,
        responsible_department_id=responsible_department_id,
        sensitive=sensitive,
        identity_hiding=identity_hiding,
        requires_human_review=requires_human_review,
        search=search,
        limit=limit,
        offset=offset,
    )
    return CategoryListResponse(
        items=[
            project_category_for_role(
                policy=policy,
                ingested_at=record.ingested_at,
                role=caller_role,
            )
            for record, policy in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{category_id}", response_model=CategoryProjectedResponse)
def get_category_endpoint(
    category_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> CategoryProjectedResponse:
    """Retrieve one Category Master entry and derived policy projected for the caller's role."""
    caller_role = UserRole(current_user.role)
    record, policy = get_category_detail(db, category_id=category_id)
    return project_category_for_role(
        policy=policy,
        ingested_at=record.ingested_at,
        role=caller_role,
    )
