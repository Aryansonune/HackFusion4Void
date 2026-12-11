"""Read-only API endpoints for the synthetic Department Directory."""

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.models.user import User, UserRole
from app.schemas.catalog import (
    DepartmentListResponse,
    DepartmentProjectedResponse,
    project_department_for_role,
)
from app.services.catalog_service import get_department_detail, list_departments

router = APIRouter(prefix="/api/v1/departments", tags=["departments"])


@router.get("", response_model=DepartmentListResponse)
def list_departments_endpoint(
    jurisdiction_type: str | None = Query(default=None, max_length=64),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> DepartmentListResponse:
    """List Department Directory entries projected strictly for the caller's role."""
    caller_role = UserRole(current_user.role)
    items, total = list_departments(
        db,
        jurisdiction_type=jurisdiction_type,
        search=search,
        limit=limit,
        offset=offset,
    )
    return DepartmentListResponse(
        items=[
            project_department_for_role(department=item, role=caller_role)
            for item in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{department_id}", response_model=DepartmentProjectedResponse)
def get_department_endpoint(
    department_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> DepartmentProjectedResponse:
    """Retrieve one Department Directory entry projected strictly for the caller's role."""
    caller_role = UserRole(current_user.role)
    department = get_department_detail(db, department_id=department_id)
    return project_department_for_role(department=department, role=caller_role)
