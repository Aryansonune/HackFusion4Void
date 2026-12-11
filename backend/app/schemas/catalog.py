"""Role-projected Pydantic response schemas for Categories and Departments Read APIs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.department import DepartmentDirectory
from app.models.user import UserRole
from app.services.category_policy import CategoryPolicy


class CategoryCitizenResponse(BaseModel):
    """Citizen-safe category view exposing reference taxonomy and requires_human_review only."""

    model_config = ConfigDict(from_attributes=True)

    category_id: str
    category: str
    subcategory: str
    responsible_department_id: str
    responsible_department: str
    sla_days: int
    default_priority: str
    requires_human_review: bool


class CategoryOfficerResponse(CategoryCitizenResponse):
    """Officer category view adding operational Category Master policy metadata."""

    default_assignee: str
    sensitive: bool
    identity_hiding: bool
    auto_resolution_allowed: bool
    auto_close_allowed: bool
    routing_mode: Literal["HUMAN_REVIEW_REQUIRED", "STANDARD_ELIGIBLE"]
    policy_note: str


class CategoryAdminResponse(CategoryOfficerResponse):
    """Admin category view exposing complete internal Category Master metadata."""

    ingested_at: datetime


CategoryProjectedResponse = (
    CategoryCitizenResponse | CategoryOfficerResponse | CategoryAdminResponse
)


class CategoryListResponse(BaseModel):
    """Paginated, role-projected list of grievance categories."""

    items: list[CategoryProjectedResponse]
    total: int
    limit: int
    offset: int


class DepartmentCitizenResponse(BaseModel):
    """Citizen-safe public department directory projection."""

    model_config = ConfigDict(from_attributes=True)

    department_id: str
    department_name: str
    service_scope: str
    jurisdiction_type: str
    jurisdiction_mapping: str


class DepartmentOfficerResponse(DepartmentCitizenResponse):
    """Officer department projection excluding demo contacts, webhook IDs, and internal notes."""


class DepartmentAdminResponse(DepartmentOfficerResponse):
    """Admin department projection exposing complete internal reference metadata."""

    contact_email_demo: str
    contact_channel: str
    mock_webhook_id: str
    is_real_contact: bool
    notes: str
    ingested_at: datetime


DepartmentProjectedResponse = (
    DepartmentCitizenResponse | DepartmentOfficerResponse | DepartmentAdminResponse
)


class DepartmentListResponse(BaseModel):
    """Paginated, role-projected list of departments."""

    items: list[DepartmentProjectedResponse]
    total: int
    limit: int
    offset: int


def project_category_for_role(
    *,
    policy: CategoryPolicy,
    ingested_at: datetime,
    role: UserRole,
) -> CategoryProjectedResponse:
    """Project an authoritative CategoryPolicy into the caller's role-permitted schema."""
    if role == UserRole.CITIZEN:
        return CategoryCitizenResponse(
            category_id=policy.category_id,
            category=policy.category,
            subcategory=policy.subcategory,
            responsible_department_id=policy.responsible_department_id,
            responsible_department=policy.responsible_department,
            sla_days=policy.sla_days,
            default_priority=policy.default_priority,
            requires_human_review=policy.requires_human_review,
        )

    officer_fields = {
        "category_id": policy.category_id,
        "category": policy.category,
        "subcategory": policy.subcategory,
        "responsible_department_id": policy.responsible_department_id,
        "responsible_department": policy.responsible_department,
        "sla_days": policy.sla_days,
        "default_priority": policy.default_priority,
        "requires_human_review": policy.requires_human_review,
        "default_assignee": policy.default_assignee,
        "sensitive": policy.sensitive,
        "identity_hiding": policy.identity_hiding,
        "auto_resolution_allowed": policy.auto_resolution_allowed,
        "auto_close_allowed": policy.auto_close_allowed,
        "routing_mode": policy.routing_mode,
        "policy_note": policy.policy_note,
    }
    if role == UserRole.OFFICER:
        return CategoryOfficerResponse(**officer_fields)
    if role == UserRole.ADMIN:
        return CategoryAdminResponse(**officer_fields, ingested_at=ingested_at)
    raise ValueError(f"Unsupported role '{role}'.")


def project_department_for_role(
    *,
    department: DepartmentDirectory,
    role: UserRole,
) -> DepartmentProjectedResponse:
    """Project a DepartmentDirectory record into the caller's role-permitted schema."""
    if role == UserRole.CITIZEN:
        return DepartmentCitizenResponse.model_validate(department)
    if role == UserRole.OFFICER:
        return DepartmentOfficerResponse.model_validate(department)
    if role == UserRole.ADMIN:
        return DepartmentAdminResponse.model_validate(department)
    raise ValueError(f"Unsupported role '{role}'.")
