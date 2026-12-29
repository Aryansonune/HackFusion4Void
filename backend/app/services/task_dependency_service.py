"""Extension 3: linked department tasks, prerequisites, hand-offs and loop protection.

All tasks live in ``cross_department_tasks`` and belong to exactly one grievance.
A task is *ready* when every prerequisite is RESOLVED, *blocked* otherwise.
The grievance cannot be resolved while any required task is unfinished.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.autonomous_routing import (
    CrossDepartmentTask,
    OfficerRoutingProfile,
    SystemNotification,
    TaskDependency,
    TaskTransfer,
    TaskTransferOutcome,
)
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance
from app.models.user import OfficerLevel, User, UserRole
from app.services.task_audit import (
    TASK_CREATED,
    TASK_DEPENDENCY_ADDED,
    TASK_DEPENDENCY_BLOCKED,
    TASK_OVERDUE_ESCALATED,
    TASK_STATUS_CHANGED,
    TASK_TRANSFER_BLOCKED,
    TASK_TRANSFERRED,
    record_task_event,
)

TASK_OPEN = "OPEN"
TASK_ACKNOWLEDGED = "ACKNOWLEDGED"
TASK_RESOLVED = "RESOLVED"

# A task may be handed over at most this many times before a human must decide.
MAX_TRANSFERS_PER_TASK = 3

# Attempts (applied or blocked) allowed per task per hour; protects senior officers from alert floods.
MAX_TRANSFER_ATTEMPTS_PER_HOUR = 10

# Tasks may only be added while the grievance is still being worked on.
_TASK_CREATION_STATUSES = frozenset(
    {"UNDER_HUMAN_REVIEW", "ASSIGNED", "IN_PROGRESS", "DISPUTED", "REOPENED"}
)


class TaskReadiness(str, Enum):
    """Derived state shown to officers: what can start now and what must wait."""

    READY = "READY"
    BLOCKED = "BLOCKED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"


class TaskGraphError(Exception):
    """Business-rule failure carrying an HTTP-friendly status code and safe message."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class TransferResult:
    """Outcome of a hand-off attempt; blocked attempts are still persisted."""

    task: CrossDepartmentTask
    transfer: TaskTransfer
    blocked: bool


# --------------------------------------------------------------------------- helpers


def _department_exists(db: Session, department_id: str) -> bool:
    return db.get(DepartmentDirectory, department_id) is not None


def _grievance_is_protected(grievance: Grievance) -> bool:
    return bool(grievance.policy_sensitive or grievance.policy_identity_hiding)


def pick_department_owner(
    db: Session,
    *,
    department_id: str,
    protected: bool,
) -> User | None:
    """Pick the active officer who should own a task in ``department_id``.

    Prefers an available designated duty officer. For protected (sensitive or
    identity-hiding) grievances only officers cleared for sensitive cases qualify.
    Returns None when nobody qualifies; the task then stays unassigned and visible
    to administrators instead of going to an uncleared officer.
    """
    stmt = select(User).where(
        User.role == UserRole.OFFICER.value,
        User.department_id == department_id,
        User.is_active.is_(True),
    )
    if protected:
        stmt = stmt.where(User.can_handle_sensitive.is_(True))
    candidates = list(db.scalars(stmt.order_by(User.created_at.asc(), User.user_id.asc())).all())
    if not candidates:
        return None
    profiles = {
        p.user_id: p
        for p in db.scalars(
            select(OfficerRoutingProfile).where(
                OfficerRoutingProfile.user_id.in_([c.user_id for c in candidates])
            )
        ).all()
    }

    def rank(user: User) -> tuple[int, int]:
        profile = profiles.get(user.user_id)
        duty = 0 if (profile and profile.is_designated_duty_officer) else 1
        available = 0 if (profile is None or profile.is_available) else 1
        return (available, duty)

    return sorted(candidates, key=rank)[0]


def _notify(
    db: Session,
    *,
    grievance_id: str,
    notification_type: str,
    title: str,
    message: str,
    recipient_user_id: str | None = None,
    recipient_role: str | None = UserRole.ADMIN.value,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        SystemNotification(
            recipient_user_id=recipient_user_id,
            recipient_role=None if recipient_user_id else recipient_role,
            grievance_id=grievance_id,
            notification_type=notification_type,
            title=title[:255],
            message=message,
            metadata_json=metadata or {},
            is_read=False,
        )
    )


def senior_officers_for(db: Session, grievance: Grievance) -> list[User]:
    """Active senior officers who may be told about this grievance.

    Seniors of the lead department come first; if there are none, any senior officer.
    Protected grievances only reach seniors cleared for sensitive cases.
    """
    stmt = select(User).where(
        User.role == UserRole.OFFICER.value,
        User.is_active.is_(True),
        User.officer_level == OfficerLevel.SENIOR.value,
    )
    if _grievance_is_protected(grievance):
        stmt = stmt.where(User.can_handle_sensitive.is_(True))
    seniors = list(db.scalars(stmt.order_by(User.created_at.asc(), User.user_id.asc())).all())
    same_department = [u for u in seniors if u.department_id == grievance.department_id]
    return same_department or seniors


def alert_senior_officers(
    db: Session,
    *,
    grievance: Grievance,
    notification_type: str,
    title: str,
    message: str,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Notify senior officers; fall back to the ADMIN role when none are eligible.

    Returns the number of individual senior officers notified (0 means admin fallback).
    """
    seniors = senior_officers_for(db, grievance)
    if not seniors:
        _notify(
            db,
            grievance_id=grievance.grievance_id,
            notification_type=notification_type,
            title=title,
            message=message,
            metadata=metadata,
        )
        return 0
    for senior in seniors:
        _notify(
            db,
            grievance_id=grievance.grievance_id,
            notification_type=notification_type,
            title=title,
            message=message,
            recipient_user_id=senior.user_id,
            metadata=metadata,
        )
    return len(seniors)


def lock_task(db: Session, task_id: str) -> CrossDepartmentTask | None:
    """Load a task with a row lock (PostgreSQL) so concurrent updates are serialised.

    SQLite has no row locks; its single-writer model already serialises writes.
    """
    return db.get(CrossDepartmentTask, task_id, with_for_update=True, populate_existing=True)


def _prerequisite_ids(db: Session, task_id: str) -> list[str]:
    return list(
        db.scalars(
            select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == task_id)
        ).all()
    )


def _would_create_cycle(db: Session, *, task_id: str, depends_on_id: str) -> bool:
    """True when making ``task_id`` wait for ``depends_on_id`` closes a dependency loop."""
    if task_id == depends_on_id:
        return True
    seen: set[str] = set()
    stack = [depends_on_id]
    while stack:
        current = stack.pop()
        if current == task_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(_prerequisite_ids(db, current))
    return False


def compute_readiness(
    task: CrossDepartmentTask,
    prerequisites: list[CrossDepartmentTask],
) -> tuple[TaskReadiness, list[str]]:
    """Return the derived readiness and the ids of unfinished prerequisites."""
    if task.status == TASK_RESOLVED:
        return TaskReadiness.COMPLETED, []
    waiting_on = [p.subtask_id for p in prerequisites if p.status != TASK_RESOLVED]
    if waiting_on:
        return TaskReadiness.BLOCKED, waiting_on
    if task.status == TASK_ACKNOWLEDGED:
        return TaskReadiness.IN_PROGRESS, []
    return TaskReadiness.READY, []


# ------------------------------------------------------------------------ serialization


def serialize_tasks(db: Session, tasks: list[CrossDepartmentTask]) -> list[dict[str, Any]]:
    """Serialize tasks with dependency, readiness and deadline information."""
    if not tasks:
        return []
    ids = [t.subtask_id for t in tasks]
    links = list(db.scalars(select(TaskDependency).where(TaskDependency.task_id.in_(ids))).all())
    prereq_by_task: dict[str, list[str]] = {}
    for link in links:
        prereq_by_task.setdefault(link.task_id, []).append(link.depends_on_task_id)
    needed = {pid for plist in prereq_by_task.values() for pid in plist}
    known = {t.subtask_id: t for t in tasks}
    missing = needed - set(known)
    if missing:
        for extra in db.scalars(
            select(CrossDepartmentTask).where(CrossDepartmentTask.subtask_id.in_(missing))
        ).all():
            known[extra.subtask_id] = extra
    transfer_counts = dict(
        db.execute(
            select(TaskTransfer.task_id, func.count())
            .where(
                TaskTransfer.task_id.in_(ids),
                TaskTransfer.outcome == TaskTransferOutcome.APPLIED.value,
            )
            .group_by(TaskTransfer.task_id)
        ).all()
    )
    now = utc_now()
    result: list[dict[str, Any]] = []
    for task in tasks:
        prereqs = [known[pid] for pid in prereq_by_task.get(task.subtask_id, []) if pid in known]
        readiness, waiting_on = compute_readiness(task, prereqs)
        overdue = bool(
            task.due_at is not None and task.status != TASK_RESOLVED and task.due_at < now
        )
        result.append(
            {
                "subtask_id": task.subtask_id,
                "task_id": task.subtask_id,
                "grievance_id": task.grievance_id,
                "title": task.title,
                "primary_department_id": task.primary_department_id,
                "secondary_department_id": task.secondary_department_id,
                "secondary_category_id": task.secondary_category_id,
                "current_department_id": task.current_department_id
                or task.secondary_department_id,
                "issue_summary": task.issue_summary,
                "status": task.status,
                "readiness": readiness.value,
                "can_start": readiness == TaskReadiness.READY,
                "waiting_on_task_ids": waiting_on,
                "depends_on_task_ids": sorted(prereq_by_task.get(task.subtask_id, [])),
                "is_required": task.is_required,
                "assigned_officer_user_id": task.assigned_officer_user_id,
                "due_at": task.due_at.isoformat() if task.due_at else None,
                "is_overdue": overdue,
                "resolved_at": task.resolved_at.isoformat() if task.resolved_at else None,
                "transfer_count": int(transfer_counts.get(task.subtask_id, 0)),
                "created_by_actor": task.created_by_actor,
                "created_at": task.created_at.isoformat(),
                "updated_at": task.updated_at.isoformat(),
            }
        )
    return result


def serialize_transfer(t: TaskTransfer) -> dict[str, Any]:
    return {
        "transfer_id": t.transfer_id,
        "task_id": t.task_id,
        "grievance_id": t.grievance_id,
        "from_department_id": t.from_department_id,
        "to_department_id": t.to_department_id,
        "transferred_by_user_id": t.transferred_by_user_id,
        "reason": t.reason,
        "outcome": t.outcome,
        "outcome_detail": t.outcome_detail,
        "created_at": t.created_at.isoformat(),
    }


def list_grievance_tasks(db: Session, grievance_id: str) -> list[CrossDepartmentTask]:
    return list(
        db.scalars(
            select(CrossDepartmentTask)
            .where(CrossDepartmentTask.grievance_id == grievance_id)
            .order_by(CrossDepartmentTask.created_at.asc(), CrossDepartmentTask.subtask_id.asc())
        ).all()
    )


def build_task_graph(db: Session, grievance_id: str) -> dict[str, Any]:
    """Full dependency view for one grievance: tasks plus what can start and what waits."""
    tasks = serialize_tasks(db, list_grievance_tasks(db, grievance_id))
    required_open = [t for t in tasks if t["is_required"] and t["status"] != TASK_RESOLVED]
    return {
        "grievance_id": grievance_id,
        "tasks": tasks,
        "can_start_task_ids": [t["task_id"] for t in tasks if t["readiness"] == "READY"],
        "blocked_task_ids": [t["task_id"] for t in tasks if t["readiness"] == "BLOCKED"],
        "in_progress_task_ids": [t["task_id"] for t in tasks if t["readiness"] == "IN_PROGRESS"],
        "completed_task_ids": [t["task_id"] for t in tasks if t["readiness"] == "COMPLETED"],
        "open_required_task_count": len(required_open),
        "all_required_tasks_complete": not required_open,
    }


def open_required_task_count(db: Session, grievance_id: str) -> int:
    """Number of required tasks not yet RESOLVED; the grievance stays open while > 0."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(CrossDepartmentTask)
            .where(
                CrossDepartmentTask.grievance_id == grievance_id,
                CrossDepartmentTask.is_required.is_(True),
                CrossDepartmentTask.status != TASK_RESOLVED,
            )
        )
        or 0
    )


# ---------------------------------------------------------------------------- mutations


def create_task(
    db: Session,
    *,
    grievance: Grievance,
    actor: User,
    department_id: str,
    title: str,
    issue_summary: str,
    due_at: datetime | None,
    is_required: bool = True,
    depends_on_task_ids: list[str] | None = None,
    commit: bool = True,
) -> CrossDepartmentTask:
    """Create a linked task for ``department_id`` with optional prerequisites."""
    if grievance.status not in _TASK_CREATION_STATUSES:
        raise TaskGraphError(
            409, f"Tasks cannot be added while the grievance is {grievance.status}."
        )
    if not _department_exists(db, department_id):
        raise TaskGraphError(422, "Unknown department.")
    now = utc_now()
    if due_at is None:
        due_at = grievance.sla_due_at if grievance.sla_due_at > now else now + timedelta(hours=24)
    if due_at <= now:
        raise TaskGraphError(422, "Task deadline must be in the future.")
    if grievance.sla_due_at > now and due_at > grievance.sla_due_at:
        raise TaskGraphError(
            422,
            "Task deadline cannot be later than the grievance SLA deadline "
            f"({grievance.sla_due_at.isoformat()}).",
        )

    prereq_ids = list(dict.fromkeys(depends_on_task_ids or []))
    for pid in prereq_ids:
        prereq = db.get(CrossDepartmentTask, pid)
        if prereq is None or prereq.grievance_id != grievance.grievance_id:
            raise TaskGraphError(422, "Prerequisite task not found on this grievance.")

    owner = pick_department_owner(
        db, department_id=department_id, protected=_grievance_is_protected(grievance)
    )
    task = CrossDepartmentTask(
        grievance_id=grievance.grievance_id,
        primary_department_id=grievance.department_id,
        secondary_department_id=department_id,
        current_department_id=department_id,
        title=title.strip(),
        issue_summary=issue_summary.strip(),
        status=TASK_OPEN,
        assigned_officer_user_id=owner.user_id if owner else None,
        due_at=due_at,
        is_required=is_required,
        created_by_actor=actor.role,
    )
    db.add(task)
    db.flush()
    for pid in prereq_ids:
        db.add(TaskDependency(task_id=task.subtask_id, depends_on_task_id=pid))
    _notify(
        db,
        grievance_id=grievance.grievance_id,
        notification_type="TASK_CREATED",
        title="Department task created",
        message=f"Task '{task.title}' assigned to {department_id}.",
        recipient_user_id=owner.user_id if owner else None,
        metadata={"task_id": task.subtask_id, "department_id": department_id},
    )
    record_task_event(
        db,
        action=TASK_CREATED,
        actor=actor,
        grievance=grievance,
        reason="task_created",
        task=task,
        department_id=department_id,
        to_status=TASK_OPEN,
        item_count=len(prereq_ids) or None,
    )
    if commit:
        db.commit()
        db.refresh(task)
    return task


def add_dependency(
    db: Session,
    *,
    task: CrossDepartmentTask,
    depends_on: CrossDepartmentTask,
    actor: User | None = None,
    commit: bool = True,
) -> TaskDependency:
    """Make ``task`` wait for ``depends_on``; rejects cross-grievance links and loops.

    ``commit=False`` lets a caller (plan confirmation) keep the link in its own transaction.
    """
    if task.grievance_id != depends_on.grievance_id:
        raise TaskGraphError(422, "Tasks must belong to the same grievance.")
    if task.status != TASK_OPEN:
        raise TaskGraphError(
            409, "Cannot add a prerequisite to a task that has already started or finished."
        )
    existing = db.get(TaskDependency, (task.subtask_id, depends_on.subtask_id))
    if existing is not None:
        return existing
    grievance = db.get(Grievance, task.grievance_id)
    assert grievance is not None
    if _would_create_cycle(db, task_id=task.subtask_id, depends_on_id=depends_on.subtask_id):
        alert_senior_officers(
            db,
            grievance=grievance,
            notification_type="DEPENDENCY_LOOP_BLOCKED",
            title="Circular task dependency blocked",
            message=(
                f"Linking task {task.subtask_id[:8]} to wait for "
                f"{depends_on.subtask_id[:8]} would create a loop; the link was rejected."
            ),
            metadata={"task_id": task.subtask_id, "depends_on_task_id": depends_on.subtask_id},
        )
        record_task_event(
            db,
            action=TASK_DEPENDENCY_BLOCKED,
            actor=actor,
            grievance=grievance,
            reason="circular_dependency_blocked",
            task=task,
            related_task_id=depends_on.subtask_id,
        )
        db.commit()
        raise TaskGraphError(
            409,
            "Circular dependency rejected: the prerequisite already depends on this task.",
        )
    link = TaskDependency(task_id=task.subtask_id, depends_on_task_id=depends_on.subtask_id)
    db.add(link)
    record_task_event(
        db,
        action=TASK_DEPENDENCY_ADDED,
        actor=actor,
        grievance=grievance,
        reason="dependency_added",
        task=task,
        related_task_id=depends_on.subtask_id,
    )
    if commit:
        db.commit()
    else:
        db.flush()
    return link


def update_task_status(
    db: Session,
    *,
    task: CrossDepartmentTask,
    new_status: str,
    actor: User | None = None,
) -> CrossDepartmentTask:
    """Move a task OPEN -> ACKNOWLEDGED -> RESOLVED, blocked until prerequisites finish."""
    if new_status not in (TASK_OPEN, TASK_ACKNOWLEDGED, TASK_RESOLVED):
        raise TaskGraphError(422, "Invalid task status.")
    if task.status == TASK_RESOLVED and new_status != TASK_RESOLVED:
        raise TaskGraphError(409, "A completed task cannot be reopened.")
    if new_status == task.status:
        return task
    if new_status == TASK_OPEN:
        raise TaskGraphError(409, "A started task cannot return to OPEN.")

    prereqs = [
        db.get(CrossDepartmentTask, pid) for pid in _prerequisite_ids(db, task.subtask_id)
    ]
    unfinished = [p for p in prereqs if p is not None and p.status != TASK_RESOLVED]
    if unfinished:
        raise TaskGraphError(
            409,
            "Task is waiting for prerequisite work: "
            + ", ".join(p.subtask_id[:8] for p in unfinished),
        )

    now = utc_now()
    previous_status = task.status
    task.status = new_status
    task.updated_at = now
    if new_status == TASK_RESOLVED:
        task.resolved_at = now
        _notify_unblocked_dependents(db, completed=task)
    grievance = db.get(Grievance, task.grievance_id)
    assert grievance is not None
    record_task_event(
        db,
        action=TASK_STATUS_CHANGED,
        actor=actor,
        grievance=grievance,
        reason="status_changed",
        task=task,
        department_id=task.current_department_id or task.secondary_department_id,
        from_status=previous_status,
        to_status=new_status,
    )
    db.commit()
    db.refresh(task)
    return task


def _notify_unblocked_dependents(db: Session, *, completed: CrossDepartmentTask) -> None:
    dependent_ids = list(
        db.scalars(
            select(TaskDependency.task_id).where(
                TaskDependency.depends_on_task_id == completed.subtask_id
            )
        ).all()
    )
    for dep_id in dependent_ids:
        dependent = db.get(CrossDepartmentTask, dep_id)
        if dependent is None or dependent.status == TASK_RESOLVED:
            continue
        others = [
            db.get(CrossDepartmentTask, pid) for pid in _prerequisite_ids(db, dep_id)
        ]
        if any(o is not None and o.subtask_id != completed.subtask_id and o.status != TASK_RESOLVED
               for o in others):
            continue
        _notify(
            db,
            grievance_id=dependent.grievance_id,
            notification_type="TASK_UNBLOCKED",
            title="Task can now start",
            message=f"Prerequisite work is complete; task '{dependent.title}' can start.",
            recipient_user_id=dependent.assigned_officer_user_id,
            metadata={"task_id": dependent.subtask_id},
        )


def _visited_departments(db: Session, task: CrossDepartmentTask) -> set[str]:
    """Every department that has already owned this task."""
    visited = {task.current_department_id or task.secondary_department_id}
    applied = db.scalars(
        select(TaskTransfer).where(
            TaskTransfer.task_id == task.subtask_id,
            TaskTransfer.outcome == TaskTransferOutcome.APPLIED.value,
        )
    ).all()
    for row in applied:
        visited.add(row.from_department_id)
        visited.add(row.to_department_id)
    return visited


def transfer_task(
    db: Session,
    *,
    task: CrossDepartmentTask,
    actor: User,
    to_department_id: str,
    reason: str,
) -> TransferResult:
    """Hand a task to another department, stopping loops (A -> B -> A) and repeats.

    A blocked attempt is stored in the history, the task stays with its current
    owner, and administrators (senior officers) are alerted.
    """
    if task.status == TASK_RESOLVED:
        raise TaskGraphError(409, "A completed task cannot be transferred.")
    if not _department_exists(db, to_department_id):
        raise TaskGraphError(422, "Unknown department.")
    from_dept = task.current_department_id or task.secondary_department_id
    if to_department_id == from_dept:
        raise TaskGraphError(409, "Task is already owned by that department.")

    grievance = db.get(Grievance, task.grievance_id)
    assert grievance is not None
    recent_attempts = int(
        db.scalar(
            select(func.count())
            .select_from(TaskTransfer)
            .where(
                TaskTransfer.task_id == task.subtask_id,
                TaskTransfer.created_at >= utc_now() - timedelta(hours=1),
            )
        )
        or 0
    )
    if recent_attempts >= MAX_TRANSFER_ATTEMPTS_PER_HOUR:
        raise TaskGraphError(
            429, "Too many hand-off attempts for this task; wait before trying again."
        )
    visited = _visited_departments(db, task)
    applied_count = int(
        db.scalar(
            select(func.count())
            .select_from(TaskTransfer)
            .where(
                TaskTransfer.task_id == task.subtask_id,
                TaskTransfer.outcome == TaskTransferOutcome.APPLIED.value,
            )
        )
        or 0
    )

    blocked_outcome: TaskTransferOutcome | None = None
    detail: str | None = None
    if to_department_id in visited:
        blocked_outcome = TaskTransferOutcome.BLOCKED_LOOP
        detail = (
            f"Circular hand-off detected: {to_department_id} already handled this task "
            f"(path: {' -> '.join(_path(db, task))} -> {to_department_id})."
        )
    elif applied_count >= MAX_TRANSFERS_PER_TASK:
        blocked_outcome = TaskTransferOutcome.BLOCKED_LIMIT
        detail = f"Transfer limit of {MAX_TRANSFERS_PER_TASK} reached; a senior officer must decide."

    transfer = TaskTransfer(
        task_id=task.subtask_id,
        grievance_id=task.grievance_id,
        from_department_id=from_dept,
        to_department_id=to_department_id,
        transferred_by_user_id=actor.user_id,
        reason=reason.strip(),
        outcome=(blocked_outcome or TaskTransferOutcome.APPLIED).value,
        outcome_detail=detail,
    )
    db.add(transfer)

    if blocked_outcome is not None:
        notified = alert_senior_officers(
            db,
            grievance=grievance,
            notification_type="TRANSFER_LOOP_ALERT",
            title="Repeated hand-off stopped: senior officer review needed",
            message=detail or "Repeated hand-off stopped.",
            metadata={
                "task_id": task.subtask_id,
                "from_department_id": from_dept,
                "attempted_department_id": to_department_id,
                "outcome": blocked_outcome.value,
            },
        )
        transfer.outcome_detail = f"{detail} Senior officers alerted: {notified or 'admin fallback'}."
        record_task_event(
            db,
            action=TASK_TRANSFER_BLOCKED,
            actor=actor,
            grievance=grievance,
            reason=(
                "circular_handoff_blocked"
                if blocked_outcome == TaskTransferOutcome.BLOCKED_LOOP
                else "transfer_limit_reached"
            ),
            task=task,
            department_id=from_dept,
            to_department_id=to_department_id,
        )
        db.commit()
        db.refresh(transfer)
        return TransferResult(task=task, transfer=transfer, blocked=True)

    owner = pick_department_owner(
        db, department_id=to_department_id, protected=_grievance_is_protected(grievance)
    )
    task.current_department_id = to_department_id
    task.assigned_officer_user_id = owner.user_id if owner else None
    task.updated_at = utc_now()
    _notify(
        db,
        grievance_id=task.grievance_id,
        notification_type="TASK_TRANSFERRED",
        title="Task handed over",
        message=f"Task '{task.title}' moved from {from_dept} to {to_department_id}.",
        recipient_user_id=owner.user_id if owner else None,
        metadata={"task_id": task.subtask_id, "from": from_dept, "to": to_department_id},
    )
    record_task_event(
        db,
        action=TASK_TRANSFERRED,
        actor=actor,
        grievance=grievance,
        reason="transferred",
        task=task,
        department_id=from_dept,
        to_department_id=to_department_id,
    )
    db.commit()
    db.refresh(task)
    db.refresh(transfer)
    return TransferResult(task=task, transfer=transfer, blocked=False)


def _path(db: Session, task: CrossDepartmentTask) -> list[str]:
    """Ordered departments that owned the task, oldest first, ending at the current one."""
    applied = list(
        db.scalars(
            select(TaskTransfer)
            .where(
                TaskTransfer.task_id == task.subtask_id,
                TaskTransfer.outcome == TaskTransferOutcome.APPLIED.value,
            )
            .order_by(TaskTransfer.created_at.asc(), TaskTransfer.transfer_id.asc())
        ).all()
    )
    if not applied:
        return [task.current_department_id or task.secondary_department_id]
    path = [applied[0].from_department_id]
    path.extend(row.to_department_id for row in applied)
    return path


def list_grievance_transfers(
    db: Session, grievance_id: str, *, limit: int = 100, offset: int = 0
) -> tuple[list[TaskTransfer], int]:
    """Page of all hand-offs on a grievance (oldest first) plus the total row count."""
    total = int(
        db.scalar(
            select(func.count())
            .select_from(TaskTransfer)
            .where(TaskTransfer.grievance_id == grievance_id)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(TaskTransfer)
            .where(TaskTransfer.grievance_id == grievance_id)
            .order_by(TaskTransfer.created_at.asc(), TaskTransfer.transfer_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return rows, total


def list_task_transfers(
    db: Session, task_id: str, *, limit: int = 50, offset: int = 0
) -> tuple[list[TaskTransfer], int]:
    """Page of the hand-off history (oldest first) plus the total row count."""
    base = select(TaskTransfer).where(TaskTransfer.task_id == task_id)
    total = int(
        db.scalar(
            select(func.count()).select_from(TaskTransfer).where(TaskTransfer.task_id == task_id)
        )
        or 0
    )
    rows = list(
        db.scalars(
            base.order_by(TaskTransfer.created_at.asc(), TaskTransfer.transfer_id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return rows, total


# ------------------------------------------------------------------- overdue escalation

_ACTIVE_GRIEVANCE_STATUSES = _TASK_CREATION_STATUSES


def escalate_overdue_tasks(
    db: Session,
    *,
    actor: User | None = None,
    as_of: datetime | None = None,
) -> list[dict[str, Any]]:
    """Escalate every unfinished task that is past its deadline, exactly once per task.

    The task owner gets a reminder and senior officers are alerted. ``as_of`` lets a
    demo use a simulated clock. A task already escalated is never processed again.
    """
    now = as_of or utc_now()
    candidates = list(
        db.scalars(
            select(CrossDepartmentTask)
            .join(Grievance, Grievance.grievance_id == CrossDepartmentTask.grievance_id)
            .where(
                CrossDepartmentTask.status != TASK_RESOLVED,
                CrossDepartmentTask.due_at.is_not(None),
                CrossDepartmentTask.due_at < now,
                CrossDepartmentTask.overdue_escalated_at.is_(None),
                Grievance.status.in_(_ACTIVE_GRIEVANCE_STATUSES),
            )
            .order_by(CrossDepartmentTask.due_at.asc(), CrossDepartmentTask.subtask_id.asc())
        ).all()
    )
    escalated: list[dict[str, Any]] = []
    for candidate in candidates:
        task = lock_task(db, candidate.subtask_id)
        if task is None or task.overdue_escalated_at is not None or task.status == TASK_RESOLVED:
            continue
        grievance = db.get(Grievance, task.grievance_id)
        assert grievance is not None
        prereqs = [db.get(CrossDepartmentTask, pid) for pid in _prerequisite_ids(db, task.subtask_id)]
        waiting_on = [p.subtask_id[:8] for p in prereqs if p is not None and p.status != TASK_RESOLVED]
        dept = task.current_department_id or task.secondary_department_id
        message = f"Task '{task.title}' ({dept}) missed its deadline of {task.due_at.isoformat()}."
        if waiting_on:
            message += " It is still waiting for prerequisite task(s): " + ", ".join(waiting_on) + "."
        task.overdue_escalated_at = now
        task.updated_at = now
        if task.assigned_officer_user_id:
            _notify(
                db,
                grievance_id=task.grievance_id,
                notification_type="TASK_OVERDUE_REMINDER",
                title="Task deadline missed",
                message=message,
                recipient_user_id=task.assigned_officer_user_id,
                metadata={"task_id": task.subtask_id},
            )
        notified = alert_senior_officers(
            db,
            grievance=grievance,
            notification_type="TASK_OVERDUE_ESCALATION",
            title="Overdue department task needs attention",
            message=message,
            metadata={"task_id": task.subtask_id, "department_id": dept},
        )
        record_task_event(
            db,
            action=TASK_OVERDUE_ESCALATED,
            actor=actor,
            grievance=grievance,
            reason="overdue_escalated",
            task=task,
            department_id=dept,
        )
        escalated.append(
            {
                "task_id": task.subtask_id,
                "grievance_id": task.grievance_id,
                "department_id": dept,
                "due_at": task.due_at.isoformat(),
                "waiting_on_task_ids": waiting_on,
                "senior_officers_notified": notified,
            }
        )
    db.commit()
    return escalated


# --------------------------------------------------------------------------- citizen view

_CITIZEN_STATUS_TEXT = {
    TaskReadiness.READY: "Ready to start",
    TaskReadiness.BLOCKED: "Waiting for an earlier step to finish",
    TaskReadiness.IN_PROGRESS: "Work in progress",
    TaskReadiness.COMPLETED: "Completed",
}


def build_citizen_progress(db: Session, grievance: Grievance) -> dict[str, Any]:
    """Plain-language progress for the citizen: no officer ids, notes or internal details.

    For protected (sensitive or identity-hiding) grievances even department names and
    task titles are withheld; only step numbers and statuses are shown.
    """
    protected = _grievance_is_protected(grievance)
    graph = build_task_graph(db, grievance.grievance_id)
    names = {
        d.department_id: d.department_name
        for d in db.scalars(select(DepartmentDirectory)).all()
    }
    order = {t["task_id"]: i + 1 for i, t in enumerate(graph["tasks"])}
    steps: list[dict[str, Any]] = []
    for task in graph["tasks"]:
        readiness = TaskReadiness(task["readiness"])
        waiting = [order[w] for w in task["waiting_on_task_ids"] if w in order]
        text = _CITIZEN_STATUS_TEXT[readiness]
        if waiting:
            text = "Waiting for step " + " and ".join(str(n) for n in waiting) + " to finish"
        dept_id = task["current_department_id"]
        steps.append(
            {
                "step": order[task["task_id"]],
                "title": None if protected else task["title"],
                "department": None if protected else names.get(dept_id, dept_id),
                "status": readiness.value,
                "status_text": text,
                "waiting_on_steps": waiting,
                "expected_by": task["due_at"],
                "is_overdue": task["is_overdue"],
            }
        )
    total = len(steps)
    done = sum(1 for s in steps if s["status"] == "COMPLETED")
    return {
        "grievance_id": grievance.grievance_id,
        "total_steps": total,
        "completed_steps": done,
        "can_start_now": sum(1 for s in steps if s["status"] == "READY"),
        "summary": (
            "No separate department steps are needed for your complaint."
            if total == 0
            else f"{done} of {total} department steps completed."
        ),
        "steps": steps,
    }
