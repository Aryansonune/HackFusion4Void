"""API routes for Silent Citizen follow-ups, reminders, and human-attention sweep."""

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.config import settings
from app.models.user import User, UserRole
from app.services.silent_citizen_service import (
    DEFAULT_DRAFT_REMINDER_MINUTES,
    DEFAULT_MAX_REMINDERS,
    DEFAULT_RESOLUTION_REMINDER_MINUTES,
    DEFAULT_URGENT_NO_REPLY_MINUTES,
    acknowledge_followup,
    list_citizen_followups_and_notifications,
    list_followup_cases_for_staff,
    run_silent_citizen_sweep,
)

router = APIRouter(prefix="/api/v1/followups", tags=["silent-citizen-followups"])

_NON_PRODUCTION_DEMO_ENVS = frozenset(
    {"development", "dev", "local", "test", "testing", "demo"}
)


def _validate_sweep_thresholds_for_env(payload: "SweepRequest") -> None:
    """Fail-closed guard: reject zero-minute demo thresholds outside explicit non-production envs."""
    has_zero_threshold = (
        payload.draft_reminder_minutes <= 0
        or payload.resolution_reminder_minutes <= 0
        or payload.urgent_no_reply_minutes <= 0
    )
    if not has_zero_threshold:
        return
    env_name = (settings.app_env or "").strip().lower()
    if env_name not in _NON_PRODUCTION_DEMO_ENVS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Zero-minute demo sweep thresholds are disabled in this environment. "
                "Provide positive reminder thresholds (>= 1 minute)."
            ),
        )


class SweepRequest(BaseModel):
    draft_reminder_minutes: int = Field(default=DEFAULT_DRAFT_REMINDER_MINUTES, ge=0, le=10080)
    resolution_reminder_minutes: int = Field(default=DEFAULT_RESOLUTION_REMINDER_MINUTES, ge=0, le=10080)
    urgent_no_reply_minutes: int = Field(default=DEFAULT_URGENT_NO_REPLY_MINUTES, ge=0, le=10080)
    max_reminders: int = Field(default=DEFAULT_MAX_REMINDERS, ge=1, le=5)


@router.get("/my-reminders")
def get_my_reminders_endpoint(
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> dict:
    """Return active follow-ups and reminder notifications for the authenticated citizen."""
    return list_citizen_followups_and_notifications(
        db, citizen_user_id=current_citizen.user_id
    )


@router.get("/cases")
def list_staff_followup_cases_endpoint(
    flagged_only: bool = False,
    closure_blocked_only: bool = False,
    current_staff: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """List silent/unresponsive citizen follow-up cases scoped to role & department."""
    items = list_followup_cases_for_staff(
        db,
        viewer=current_staff,
        flagged_only=flagged_only,
        closure_blocked_only=closure_blocked_only,
    )
    return {"items": items, "total": len(items)}


@router.post("/run-sweep")
def run_followup_sweep_endpoint(
    payload: SweepRequest,
    current_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Admin-triggered idempotent follow-up sweep (0-min demo thresholds blocked in production)."""
    _validate_sweep_thresholds_for_env(payload)
    return run_silent_citizen_sweep(
        db,
        draft_reminder_minutes=payload.draft_reminder_minutes,
        resolution_reminder_minutes=payload.resolution_reminder_minutes,
        urgent_no_reply_minutes=payload.urgent_no_reply_minutes,
        max_reminders=payload.max_reminders,
        triggered_by_user_id=current_admin.user_id,
    )


@router.post("/{followup_id}/acknowledge")
def acknowledge_followup_endpoint(
    followup_id: str = Path(..., min_length=1, max_length=64),
    current_staff: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Mark a flagged silent-citizen follow-up as acknowledged by a human officer/admin."""
    return acknowledge_followup(db, followup_id=followup_id, staff_user=current_staff)
