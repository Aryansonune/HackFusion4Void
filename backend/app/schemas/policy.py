"""Pydantic schemas for Extension 1 policy CSV import and strict validation."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PolicyValidationErrorItem(BaseModel):
    """Structured deterministic validation error without sensitive citizen data."""

    model_config = ConfigDict(extra="forbid")

    file_name: str
    row_number: int | None = None
    record_id: str | None = None
    field_name: str | None = None
    error_code: str
    message: str


class PolicyImportSummaryCounts(BaseModel):
    """Row counts per configuration file in a policy snapshot."""

    model_config = ConfigDict(extra="forbid")

    departments: int = 0
    fields: int = 0
    categories: int = 0
    local_rules: int = 0


class PolicyImportResponse(BaseModel):
    """Response returned by policy snapshot import & validation."""

    model_config = ConfigDict(extra="forbid")

    version_id: str | None = None
    version_code: str
    status: Literal["VALIDATED", "REJECTED"]
    import_request_id: str | None = None
    content_hash: str
    idempotent_replay: bool = False
    counts: PolicyImportSummaryCounts
    errors: list[PolicyValidationErrorItem] = Field(default_factory=list)
    active_version_code: str | None = None


class PolicyVersionSummaryItem(BaseModel):
    """Summary of a persisted policy version."""

    model_config = ConfigDict(extra="forbid")

    version_id: str
    version_code: str
    policy_scope: str
    status: str
    import_request_id: str | None = None
    content_hash: str
    created_at: datetime
    validated_at: datetime | None = None
    activated_at: datetime | None = None
    superseded_at: datetime | None = None
    counts: PolicyImportSummaryCounts


class PolicyVersionListResponse(BaseModel):
    """List of policy versions and the current active version code."""

    model_config = ConfigDict(extra="forbid")

    active_version_code: str | None = None
    items: list[PolicyVersionSummaryItem] = Field(default_factory=list)


class PolicyActivationRequest(BaseModel):
    """Optional request metadata for runtime policy activation."""

    model_config = ConfigDict(extra="forbid")

    activation_request_id: str | None = Field(default=None, max_length=128)


class PolicyActivationResponse(BaseModel):
    """Structured response returned after runtime policy activation."""

    model_config = ConfigDict(extra="forbid")

    version_id: str
    version_code: str
    previous_active_version_code: str | None = None
    status: str
    activated_at: datetime | None = None
    reconciled_open_grievances: int = 0
    grievances_missing_fields: int = 0
    idempotent_replay: bool = False
    activation_request_id: str | None = None
