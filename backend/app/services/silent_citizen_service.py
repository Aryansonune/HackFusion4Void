"""Silent citizen follow-up, reminder, and human-attention sweep service.

Hard invariants:
1. Silence NEVER counts as agreement that a problem is fixed.
2. No reminder/sweep job may transition a RESOLVED grievance to CLOSED.
3. Urgent (HIGH/CRITICAL) or protected (sensitive/identity_hiding) cases with
   missing replies are flagged for human officer attention.
4. Every reminder/flag event uses a unique event_key so repeated sweeps are idempotent.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import sqlite_write_ctx
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditAgentName,
    AuditResourceType,
    AuditRetentionClass,
)
from app.models.autonomous_routing import SystemNotification
from app.models.grievance import Grievance, GrievancePriority, GrievanceStatus
from app.models.grievance_assignment import GrievanceAssignment
from app.models.intake_draft import IntakeDraft, IntakeDraftStatus
from app.models.silent_followup import (
    CitizenFollowupEvent,
    CitizenFollowupState,
    FollowupKind,
    FollowupStatus,
)
from app.models.user import User, UserRole
from app.schemas.audit import AuditMetadataBase, register_audit_event_schema
from app.services.audit_service import add_success_audit

DEFAULT_DRAFT_REMINDER_MINUTES = 60
DEFAULT_RESOLUTION_REMINDER_MINUTES = 120
DEFAULT_URGENT_NO_REPLY_MINUTES = 60
DEFAULT_MAX_REMINDERS = 2

_FOLLOWUP_ACK_ACTION = "FOLLOWUP_ACKNOWLEDGED"
_FOLLOWUP_SCHEMAS_REGISTERED = False


class _FollowupAckMetadata(AuditMetadataBase):
    """Strict non-PII allowlisted metadata for silent-citizen follow-up acknowledgements."""

    followup_id: str
    grievance_id: str | None = None
    draft_id: str | None = None
    kind: Literal["DRAFT_INCOMPLETE", "CLARIFICATION", "RESOLUTION_CONFIRMATION"]
    department_id: str | None = None
    policy_sensitive: bool
    policy_identity_hiding: bool
    outcome_reason: Literal["acknowledged"]


def _ensure_followup_audit_schemas() -> None:
    global _FOLLOWUP_SCHEMAS_REGISTERED
    if _FOLLOWUP_SCHEMAS_REGISTERED:
        return
    register_audit_event_schema(
        _FOLLOWUP_ACK_ACTION,
        _FollowupAckMetadata,
        summary_builder=lambda meta, _outcome: (
            f"Staff acknowledged silent-citizen follow-up "
            f"(followup={meta.followup_id}, kind={meta.kind}, "
            f"dept={meta.department_id or 'none'})."
        ),
    )
    _FOLLOWUP_SCHEMAS_REGISTERED = True


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _get_or_create_state(
    db: Session,
    *,
    target_key: str,
    citizen_user_id: str,
    kind: FollowupKind,
    awaiting_since: datetime,
    grievance_id: str | None = None,
    draft_id: str | None = None,
) -> CitizenFollowupState:
    row = db.scalar(
        select(CitizenFollowupState).where(CitizenFollowupState.target_key == target_key)
    )
    if row is not None:
        return row
    candidate = CitizenFollowupState(
        followup_id=str(uuid.uuid4()),
        target_key=target_key,
        citizen_user_id=citizen_user_id,
        grievance_id=grievance_id,
        draft_id=draft_id,
        kind=kind.value,
        status=FollowupStatus.AWAITING_REPLY.value,
        awaiting_since=_ensure_utc(awaiting_since),
        reminder_count=0,
        flagged_for_human=False,
        closure_blocked_no_consent=False,
    )
    try:
        with db.begin_nested():
            db.add(candidate)
            db.flush()
        return candidate
    except IntegrityError:
        existing = db.scalar(
            select(CitizenFollowupState).where(CitizenFollowupState.target_key == target_key)
        )
        if existing is not None:
            return existing
        raise


def _record_event_once(
    db: Session,
    *,
    state: CitizenFollowupState,
    event_key: str,
    event_type: str,
    message: str,
    metadata: dict | None = None,
) -> bool:
    existing = db.scalar(
        select(CitizenFollowupEvent).where(CitizenFollowupEvent.event_key == event_key)
    )
    if existing is not None:
        return False
    event = CitizenFollowupEvent(
        event_id=str(uuid.uuid4()),
        followup_id=state.followup_id,
        event_key=event_key,
        event_type=event_type,
        message=message,
        metadata_json=metadata or {},
    )
    try:
        # Use a savepoint so a unique event_key race on PostgreSQL/SQLite never poisons the outer tx.
        with db.begin_nested():
            db.add(event)
            db.flush()
        return True
    except IntegrityError:
        # Only swallow if this exact event_key already exists; re-raise unrelated IntegrityErrors.
        conflict = db.scalar(
            select(CitizenFollowupEvent.event_id).where(CitizenFollowupEvent.event_key == event_key)
        )
        if conflict is not None:
            return False
        raise


def _notify_user(
    db: Session,
    *,
    recipient_user_id: str,
    grievance_id: str | None,
    notification_type: str,
    title: str,
    message: str,
    metadata: dict | None = None,
) -> None:
    db.add(
        SystemNotification(
            notification_id=str(uuid.uuid4()),
            recipient_user_id=recipient_user_id,
            grievance_id=grievance_id,
            notification_type=notification_type,
            title=title,
            message=message,
            metadata_json=metadata or {},
            is_read=False,
        )
    )


def _find_staff_recipients(db: Session, grievance: Grievance) -> list[str]:
    recipients: set[str] = set()
    active_assignment = db.scalar(
        select(GrievanceAssignment).where(
            GrievanceAssignment.grievance_id == grievance.grievance_id,
            GrievanceAssignment.is_active.is_(True),
        )
    )
    if active_assignment and active_assignment.officer_user_id:
        recipients.add(active_assignment.officer_user_id)
    admins = db.scalars(
        select(User.user_id).where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
    ).all()
    recipients.update(admins)
    return sorted(recipients)


def _sync_resolved_explicit_closures(db: Session) -> None:
    """Mark follow-ups resolved when citizen/admin explicitly closed or submitted the target."""
    open_states = db.scalars(
        select(CitizenFollowupState).where(
            CitizenFollowupState.status != FollowupStatus.CLOSED_BY_EXPLICIT_ACTION.value
        )
    ).all()
    for state in open_states:
        if state.draft_id:
            draft = db.get(IntakeDraft, state.draft_id)
            if draft is None or draft.status in {
                IntakeDraftStatus.CONFIRMED_SUBMITTED.value,
                IntakeDraftStatus.ABANDONED.value,
            }:
                state.status = FollowupStatus.CLOSED_BY_EXPLICIT_ACTION.value
                state.flagged_for_human = False
        elif state.grievance_id and state.kind == FollowupKind.RESOLUTION_CONFIRMATION.value:
            g = db.get(Grievance, state.grievance_id)
            if g is not None and g.status in {
                GrievanceStatus.CLOSED.value,
                GrievanceStatus.DISPUTED.value,
                GrievanceStatus.REOPENED.value,
            }:
                state.status = FollowupStatus.CLOSED_BY_EXPLICIT_ACTION.value
                state.flagged_for_human = False


def run_silent_citizen_sweep(
    db: Session,
    *,
    draft_reminder_minutes: int = DEFAULT_DRAFT_REMINDER_MINUTES,
    resolution_reminder_minutes: int = DEFAULT_RESOLUTION_REMINDER_MINUTES,
    urgent_no_reply_minutes: int = DEFAULT_URGENT_NO_REPLY_MINUTES,
    max_reminders: int = DEFAULT_MAX_REMINDERS,
    triggered_by_user_id: str | None = None,
) -> dict:
    """Run an idempotent follow-up sweep across unfinished drafts and silent grievances.

    NEVER transitions RESOLVED -> CLOSED. Silence never counts as consent.
    """
    now = utc_now()
    stats = {
        "drafts_checked": 0,
        "grievances_checked": 0,
        "reminders_sent": 0,
        "flagged_for_human": 0,
        "closures_blocked_no_consent": 0,
        "ran_at": now.isoformat(),
    }

    with sqlite_write_ctx(db):
        _sync_resolved_explicit_closures(db)

        # 1. Unfinished intake drafts (ACTIVE / READY_FOR_REVIEW) — remind, never submit or delete
        draft_cutoff = now - timedelta(minutes=max(0, draft_reminder_minutes))
        drafts = list(
            db.scalars(
                select(IntakeDraft).where(
                    IntakeDraft.status.in_(
                        (IntakeDraftStatus.ACTIVE.value, IntakeDraftStatus.READY_FOR_REVIEW.value)
                    )
                )
            ).all()
        )
        stats["drafts_checked"] = len(drafts)

        for draft in drafts:
            updated = _ensure_utc(draft.updated_at)
            if updated > draft_cutoff:
                continue
            state = _get_or_create_state(
                db,
                target_key=f"draft:{draft.draft_id}:incomplete",
                citizen_user_id=draft.citizen_user_id,
                draft_id=draft.draft_id,
                kind=FollowupKind.DRAFT_INCOMPLETE,
                awaiting_since=updated,
            )
            if state.reminder_count < max_reminders:
                next_num = state.reminder_count + 1
                msg = (
                    "Your unfinished grievance draft is safely saved. "
                    "Resume and confirm it whenever you are back online."
                )
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:reminder:{next_num}",
                    event_type="DRAFT_REMINDER_SENT",
                    message=msg,
                    metadata={"draft_id": draft.draft_id, "reminder_number": next_num},
                ):
                    state.reminder_count = next_num
                    state.last_reminder_at = now
                    _notify_user(
                        db,
                        recipient_user_id=draft.citizen_user_id,
                        grievance_id=None,
                        notification_type="CITIZEN_DRAFT_REMINDER",
                        title="Saved draft waiting to finish",
                        message=msg,
                        metadata={"draft_id": draft.draft_id, "reminder_number": next_num},
                    )
                    stats["reminders_sent"] += 1

        # 2. RESOLVED grievances awaiting explicit citizen confirmation — SILENCE ≠ CONSENT!
        res_cutoff = now - timedelta(minutes=max(0, resolution_reminder_minutes))
        resolved_cases = list(
            db.scalars(
                select(Grievance).where(Grievance.status == GrievanceStatus.RESOLVED.value)
            ).all()
        )
        stats["grievances_checked"] += len(resolved_cases)

        for g in resolved_cases:
            since = _ensure_utc(g.resolved_at or g.updated_at)
            if since > res_cutoff:
                continue
            state = _get_or_create_state(
                db,
                target_key=f"grievance:{g.grievance_id}:resolution_confirm",
                citizen_user_id=g.citizen_user_id,
                grievance_id=g.grievance_id,
                kind=FollowupKind.RESOLUTION_CONFIRMATION,
                awaiting_since=since,
            )
            # Hard invariant: ALWAYS mark closure blocked when citizen hasn't replied
            is_urgent_or_protected = bool(
                g.policy_sensitive
                or g.policy_identity_hiding
                or g.priority in {GrievancePriority.HIGH.value, GrievancePriority.CRITICAL.value}
            )
            if state.reminder_count < max_reminders:
                next_num = state.reminder_count + 1
                msg = (
                    f"Your grievance ({g.title}) was marked resolved. Please confirm if it is "
                    "fixed or dispute to reopen it. Your silence will NOT close this case."
                )
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:reminder:{next_num}",
                    event_type="RESOLUTION_REMINDER_SENT",
                    message=msg,
                    metadata={"grievance_id": g.grievance_id, "reminder_number": next_num},
                ):
                    state.reminder_count = next_num
                    state.last_reminder_at = now
                    _notify_user(
                        db,
                        recipient_user_id=g.citizen_user_id,
                        grievance_id=g.grievance_id,
                        notification_type="CITIZEN_CONFIRMATION_REMINDER",
                        title="Please confirm if your issue is fixed",
                        message=msg,
                        metadata={"grievance_id": g.grievance_id, "reminder_number": next_num},
                    )
                    stats["reminders_sent"] += 1

            # Once reminders are exhausted OR immediately for urgent cases, block auto-close & flag!
            if not state.closure_blocked_no_consent and state.reminder_count >= max_reminders:
                state.closure_blocked_no_consent = True
                reason = (
                    "Citizen did not reply to resolution reminders. "
                    "Silence NEVER counts as agreement — automatic closure blocked."
                )
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:closure_blocked",
                    event_type="CLOSURE_BLOCKED_NO_CONSENT",
                    message=reason,
                    metadata={"grievance_id": g.grievance_id, "status_preserved": g.status},
                ):
                    add_success_audit(
                        db,
                        action=AuditAction.AI_ACTION_BLOCKED,
                        actor_type=AuditActorType.AI_SYSTEM,
                        actor_user_id=None,
                        resource_type=AuditResourceType.GRIEVANCE,
                        resource_id=g.grievance_id,
                        policy_sensitive=g.policy_sensitive,
                        policy_identity_hiding=g.policy_identity_hiding,
                        has_grievance=True,
                        agent_name=AuditAgentName.WORKFLOW_ORCHESTRATOR.value,
                        model_name=settings.ai_default_model,
                        metadata={
                            "agent_name": AuditAgentName.WORKFLOW_ORCHESTRATOR.value,
                            "model_name": settings.ai_default_model,
                            "policy_rule": "AI_AUTO_CLOSE_BLOCKED",
                            "attempted_status": GrievanceStatus.CLOSED.value,
                            "outcome_reason": "ai_closure_prohibited",
                        },
                    )
                    stats["closures_blocked_no_consent"] += 1

            if is_urgent_or_protected and not state.flagged_for_human:
                reason = (
                    f"Urgent/sensitive case ({g.priority}) has no citizen reply to resolution "
                    "confirmation. Human officer outreach required."
                )
                state.flagged_for_human = True
                state.flagged_reason = reason
                state.status = FollowupStatus.FLAGGED_FOR_HUMAN.value
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:flagged_human",
                    event_type="FLAGGED_FOR_HUMAN_NO_REPLY",
                    message=reason,
                    metadata={"grievance_id": g.grievance_id, "priority": g.priority},
                ):
                    for staff_id in _find_staff_recipients(db, g):
                        _notify_user(
                            db,
                            recipient_user_id=staff_id,
                            grievance_id=g.grievance_id,
                            notification_type="SILENT_CITIZEN_URGENT_FLAG",
                            title="Urgent case: citizen unresponsive",
                            message=reason,
                            metadata={"grievance_id": g.grievance_id},
                        )
                    stats["flagged_for_human"] += 1

        # 3. Active urgent / sensitive grievances awaiting reply/clarification
        urgent_cutoff = now - timedelta(minutes=max(0, urgent_no_reply_minutes))
        active_urgent = list(
            db.scalars(
                select(Grievance).where(
                    Grievance.status.in_(
                        (
                            GrievanceStatus.UNDER_HUMAN_REVIEW.value,
                            GrievanceStatus.ASSIGNED.value,
                            GrievanceStatus.IN_PROGRESS.value,
                            GrievanceStatus.REOPENED.value,
                        )
                    )
                )
            ).all()
        )
        stats["grievances_checked"] += len(active_urgent)

        for g in active_urgent:
            is_urgent_or_protected = bool(
                g.policy_sensitive
                or g.policy_identity_hiding
                or g.priority in {GrievancePriority.HIGH.value, GrievancePriority.CRITICAL.value}
            )
            if not is_urgent_or_protected:
                continue
            since = _ensure_utc(g.updated_at)
            if since > urgent_cutoff:
                continue
            state = _get_or_create_state(
                db,
                target_key=f"grievance:{g.grievance_id}:clarification",
                citizen_user_id=g.citizen_user_id,
                grievance_id=g.grievance_id,
                kind=FollowupKind.CLARIFICATION,
                awaiting_since=since,
            )
            if state.reminder_count < max_reminders:
                next_num = state.reminder_count + 1
                msg = (
                    f"Urgent update requested on your grievance ({g.title}). "
                    "If we do not hear from you, an officer will follow up directly."
                )
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:reminder:{next_num}",
                    event_type="CLARIFICATION_REMINDER_SENT",
                    message=msg,
                    metadata={"grievance_id": g.grievance_id, "reminder_number": next_num},
                ):
                    state.reminder_count = next_num
                    state.last_reminder_at = now
                    _notify_user(
                        db,
                        recipient_user_id=g.citizen_user_id,
                        grievance_id=g.grievance_id,
                        notification_type="CITIZEN_CLARIFICATION_REMINDER",
                        title="Reply needed on urgent grievance",
                        message=msg,
                        metadata={"grievance_id": g.grievance_id, "reminder_number": next_num},
                    )
                    stats["reminders_sent"] += 1

            if not state.flagged_for_human:
                reason = (
                    f"Urgent/sensitive grievance ({g.priority}, sensitive={g.policy_sensitive}) "
                    "has no citizen response. Flagged for human attention."
                )
                state.flagged_for_human = True
                state.flagged_reason = reason
                state.status = FollowupStatus.FLAGGED_FOR_HUMAN.value
                if _record_event_once(
                    db,
                    state=state,
                    event_key=f"{state.target_key}:flagged_human",
                    event_type="FLAGGED_FOR_HUMAN_NO_REPLY",
                    message=reason,
                    metadata={"grievance_id": g.grievance_id, "priority": g.priority},
                ):
                    for staff_id in _find_staff_recipients(db, g):
                        _notify_user(
                            db,
                            recipient_user_id=staff_id,
                            grievance_id=g.grievance_id,
                            notification_type="SILENT_CITIZEN_URGENT_FLAG",
                            title="Urgent case flagged: citizen silent",
                            message=reason,
                            metadata={"grievance_id": g.grievance_id},
                        )
                    add_success_audit(
                        db,
                        action=AuditAction.AI_POLICY_EVALUATED,
                        actor_type=AuditActorType.AI_SYSTEM,
                        actor_user_id=None,
                        resource_type=AuditResourceType.GRIEVANCE,
                        resource_id=g.grievance_id,
                        policy_sensitive=g.policy_sensitive,
                        policy_identity_hiding=g.policy_identity_hiding,
                        has_grievance=True,
                        agent_name=AuditAgentName.PREDICTIVE_AGENT.value,
                        model_name=settings.ai_default_model,
                        metadata={
                            "agent_name": AuditAgentName.PREDICTIVE_AGENT.value,
                            "model_name": settings.ai_default_model,
                            "policy_rule": (
                                "SENSITIVE_HUMAN_REVIEW"
                                if g.policy_sensitive
                                else "IDENTITY_HIDING_HUMAN_REVIEW"
                                if g.policy_identity_hiding
                                else "CATEGORY_MASTER_STANDARD"
                            ),
                            "policy_routing_mode": (
                                "HUMAN_REVIEW_REQUIRED"
                                if (g.policy_sensitive or g.policy_identity_hiding or g.policy_requires_human_review)
                                else "STANDARD_ELIGIBLE"
                            ),
                            "policy_sensitive": bool(g.policy_sensitive),
                            "policy_identity_hiding": bool(g.policy_identity_hiding),
                            "outcome_reason": "escalated_to_human_review",
                        },
                    )
                    stats["flagged_for_human"] += 1

        db.commit()

    return stats


def serialize_followup(db: Session, state: CitizenFollowupState, *, staff_view: bool = False) -> dict:
    g = db.get(Grievance, state.grievance_id) if state.grievance_id else None
    d = db.get(IntakeDraft, state.draft_id) if state.draft_id else None
    return {
        "followup_id": state.followup_id,
        "grievance_id": state.grievance_id,
        "draft_id": state.draft_id,
        "kind": state.kind,
        "status": state.status,
        "title": g.title if g else (d.title or "Unfinished draft" if d else "Follow-up"),
        "grievance_status": g.status if g else (d.status if d else None),
        "priority": g.priority if g else None,
        "department_id": g.department_id if g else None,
        "sensitive": bool(g.policy_sensitive) if g else False,
        "awaiting_since": state.awaiting_since.isoformat(),
        "reminder_count": state.reminder_count,
        "last_reminder_at": state.last_reminder_at.isoformat() if state.last_reminder_at else None,
        "flagged_for_human": state.flagged_for_human,
        "flagged_reason": state.flagged_reason,
        "closure_blocked_no_consent": state.closure_blocked_no_consent,
        "acknowledged_at": state.acknowledged_at.isoformat() if state.acknowledged_at else None,
        **({"citizen_user_id": state.citizen_user_id} if staff_view and not (g and g.policy_identity_hiding) else {}),
    }


def list_followup_cases_for_staff(
    db: Session,
    *,
    viewer: User,
    flagged_only: bool = False,
    closure_blocked_only: bool = False,
) -> list[dict]:
    stmt = select(CitizenFollowupState).where(
        CitizenFollowupState.status != FollowupStatus.CLOSED_BY_EXPLICIT_ACTION.value
    )
    if flagged_only:
        stmt = stmt.where(CitizenFollowupState.flagged_for_human.is_(True))
    if closure_blocked_only:
        stmt = stmt.where(CitizenFollowupState.closure_blocked_no_consent.is_(True))

    rows = list(
        db.scalars(
            stmt.order_by(
                CitizenFollowupState.flagged_for_human.desc(),
                CitizenFollowupState.closure_blocked_no_consent.desc(),
                CitizenFollowupState.updated_at.desc(),
            ).limit(100)
        ).all()
    )

    out: list[dict] = []
    for s in rows:
        # Strict department / sensitive scope isolation for officers!
        if viewer.role == UserRole.OFFICER.value:
            if not s.grievance_id:
                continue
            g = db.get(Grievance, s.grievance_id)
            if g is None or g.department_id != viewer.department_id:
                continue
            if (g.policy_sensitive or g.policy_identity_hiding) and not viewer.can_handle_sensitive:
                continue
        out.append(serialize_followup(db, s, staff_view=True))
    return out


def list_citizen_followups_and_notifications(db: Session, *, citizen_user_id: str) -> dict:
    reminders = list(
        db.scalars(
            select(SystemNotification)
            .where(SystemNotification.recipient_user_id == citizen_user_id)
            .order_by(SystemNotification.created_at.desc())
            .limit(50)
        ).all()
    )
    states = list(
        db.scalars(
            select(CitizenFollowupState)
            .where(
                CitizenFollowupState.citizen_user_id == citizen_user_id,
                CitizenFollowupState.status != FollowupStatus.CLOSED_BY_EXPLICIT_ACTION.value,
            )
            .order_by(CitizenFollowupState.updated_at.desc())
        ).all()
    )
    return {
        "followups": [serialize_followup(db, s, staff_view=False) for s in states],
        "notifications": [
            {
                "notification_id": n.notification_id,
                "grievance_id": n.grievance_id,
                "notification_type": n.notification_type,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n in reminders
        ],
    }


def acknowledge_followup(db: Session, *, followup_id: str, staff_user: User) -> dict:
    _ensure_followup_audit_schemas()
    state = db.get(CitizenFollowupState, followup_id)
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Follow-up not found.")
    grievance = db.get(Grievance, state.grievance_id) if state.grievance_id else None
    if staff_user.role == UserRole.OFFICER.value:
        if grievance is None or grievance.department_id != staff_user.department_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Outside department scope.")
        if (grievance.policy_sensitive or grievance.policy_identity_hiding) and not staff_user.can_handle_sensitive:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not cleared for sensitive cases.")

    # Idempotent repeat acknowledgement: preserve original actor/timestamp and avoid duplicate audits.
    if state.status == FollowupStatus.HUMAN_ACKNOWLEDGED.value:
        return serialize_followup(db, state, staff_view=True)

    actor_type = (
        AuditActorType.ADMIN if staff_user.role == UserRole.ADMIN.value else AuditActorType.OFFICER
    )
    policy_sensitive = bool(grievance.policy_sensitive) if grievance else False
    policy_identity_hiding = bool(grievance.policy_identity_hiding) if grievance else False

    with sqlite_write_ctx(db):
        state.status = FollowupStatus.HUMAN_ACKNOWLEDGED.value
        state.acknowledged_by_user_id = staff_user.user_id
        state.acknowledged_at = utc_now()
        add_success_audit(
            db,
            action=_FOLLOWUP_ACK_ACTION,
            actor_type=actor_type,
            actor_user_id=staff_user.user_id,
            resource_type=(
                AuditResourceType.GRIEVANCE if state.grievance_id else AuditResourceType.WORKFLOW
            ),
            resource_id=state.grievance_id or state.followup_id,
            policy_sensitive=policy_sensitive,
            policy_identity_hiding=policy_identity_hiding,
            has_grievance=state.grievance_id is not None,
            metadata={
                "followup_id": state.followup_id,
                "grievance_id": state.grievance_id,
                "draft_id": state.draft_id,
                "kind": state.kind,
                "department_id": grievance.department_id if grievance else None,
                "policy_sensitive": policy_sensitive,
                "policy_identity_hiding": policy_identity_hiding,
                "outcome_reason": "acknowledged",
            },
        )
        db.commit()
    return serialize_followup(db, state, staff_view=True)
