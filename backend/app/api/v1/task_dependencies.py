"""Extension 3 API: linked department tasks, dependencies and hand-offs for one grievance."""

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.db.types import utc_now
from app.models.autonomous_routing import CrossDepartmentTask
from app.models.grievance import Grievance
from app.models.audit_log import AuditActorType, AuditResourceType
from app.models.user import OfficerLevel, User, UserRole
from app.services.audit_service import add_success_audit
from app.services.task_audit import OFFICER_LEVEL_CHANGED, ensure_task_audit_schemas_registered
from app.services.task_dependency_service import (
    TaskGraphError,
    add_dependency,
    build_citizen_progress,
    build_task_graph,
    create_task,
    escalate_overdue_tasks,
    list_grievance_transfers,
    list_task_transfers,
    lock_task,
    serialize_tasks,
    serialize_transfer,
    transfer_task,
    update_task_status,
)
from app.services.task_suggestion_service import confirm_task_plan, suggest_task_plan

router = APIRouter(prefix="/api/v1/routing", tags=["department-task-dependencies"])


class CreateTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=3, max_length=200)
    issue_summary: str = Field(min_length=3, max_length=2000)
    due_at: datetime | None = None
    due_in_hours: int | None = Field(default=None, ge=1, le=24 * 180)
    is_required: bool = True
    depends_on_task_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("due_at")
    @classmethod
    def _due_at_must_be_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("due_at must include a timezone.")
        return value


class AddDependencyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depends_on_task_id: str = Field(min_length=1, max_length=64)


class TransferTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_department_id: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=3, max_length=1000)


class TaskStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern="^(OPEN|ACKNOWLEDGED|RESOLVED)$")


def _raise(exc: TaskGraphError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _load_grievance(db: Session, grievance_id: str) -> Grievance:
    grievance = db.get(Grievance, grievance_id.strip())
    if grievance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    return grievance


def _load_task(db: Session, task_id: str, *, lock: bool = False) -> CrossDepartmentTask:
    """Load a task; ``lock=True`` takes a row lock so concurrent updates are serialised."""
    task = lock_task(db, task_id.strip()) if lock else db.get(CrossDepartmentTask, task_id.strip())
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    return task


def _protected(grievance: Grievance) -> bool:
    return bool(grievance.policy_sensitive or grievance.policy_identity_hiding)


def _officer_clearance_ok(user: User, grievance: Grievance) -> bool:
    return not _protected(grievance) or bool(user.can_handle_sensitive)


def _require_lead_access(user: User, grievance: Grievance) -> None:
    """Admins, or cleared officers of the grievance's lead department, may shape the task graph."""
    if user.role == UserRole.ADMIN.value:
        return
    if user.department_id != grievance.department_id or not _officer_clearance_ok(user, grievance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")


def _require_owner_access(user: User, task: CrossDepartmentTask, grievance: Grievance) -> None:
    """Admins, or cleared officers of the department that currently owns the task."""
    if user.role == UserRole.ADMIN.value:
        return
    owner_dept = task.current_department_id or task.secondary_department_id
    if user.department_id != owner_dept or not _officer_clearance_ok(user, grievance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Department access denied.")


def _with_update_rights(graph: dict[str, Any], user: User, grievance: Grievance) -> dict[str, Any]:
    """Tell the screen which tasks this viewer may act on (same rule as the update endpoints)."""
    for task in graph.get("tasks", []):
        try:
            _require_owner_access(
                user,
                CrossDepartmentTask(
                    current_department_id=task.get("current_department_id"),
                    secondary_department_id=task.get("secondary_department_id"),
                ),
                grievance,
            )
            task["can_update"] = True
        except HTTPException:
            task["can_update"] = False
    return graph


def _can_read_graph(db: Session, user: User, grievance: Grievance) -> bool:
    if user.role == UserRole.ADMIN.value:
        return True
    if not _officer_clearance_ok(user, grievance) or user.department_id is None:
        return False
    if user.department_id == grievance.department_id:
        return True
    involved = db.scalar(
        select(CrossDepartmentTask.subtask_id)
        .where(
            CrossDepartmentTask.grievance_id == grievance.grievance_id,
            or_(
                CrossDepartmentTask.current_department_id == user.department_id,
                CrossDepartmentTask.secondary_department_id == user.department_id,
            ),
        )
        .limit(1)
    )
    return involved is not None


@router.get("/grievances/{grievance_id}/tasks")
def get_grievance_task_graph_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Tasks of one grievance with what can start, what must wait and what is complete."""
    grievance = _load_grievance(db, grievance_id)
    if not _can_read_graph(db, current_user, grievance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    return _with_update_rights(build_task_graph(db, grievance.grievance_id), current_user, grievance)


@router.post("/grievances/{grievance_id}/tasks", status_code=status.HTTP_201_CREATED)
def create_grievance_task_endpoint(
    payload: CreateTaskRequest,
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a linked task for another department, optionally waiting on other tasks."""
    grievance = _load_grievance(db, grievance_id)
    _require_lead_access(current_user, grievance)
    if payload.due_at is not None and payload.due_in_hours is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide either due_at or due_in_hours, not both.",
        )
    due_at = payload.due_at
    if payload.due_in_hours is not None:
        due_at = utc_now() + timedelta(hours=payload.due_in_hours)
    try:
        task = create_task(
            db,
            grievance=grievance,
            actor=current_user,
            department_id=payload.department_id.strip(),
            title=payload.title,
            issue_summary=payload.issue_summary,
            due_at=due_at,
            is_required=payload.is_required,
            depends_on_task_ids=[t.strip() for t in payload.depends_on_task_ids],
        )
    except TaskGraphError as exc:
        raise _raise(exc) from exc
    return serialize_tasks(db, [task])[0]


@router.post("/cross-department-tasks/{task_id}/dependencies", status_code=status.HTTP_201_CREATED)
def add_task_dependency_endpoint(
    payload: AddDependencyRequest,
    task_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Make a task wait for another task of the same grievance; circular links are rejected."""
    task = _load_task(db, task_id, lock=True)
    grievance = _load_grievance(db, task.grievance_id)
    _require_lead_access(current_user, grievance)
    depends_on = _load_task(db, payload.depends_on_task_id)
    try:
        add_dependency(db, task=task, depends_on=depends_on, actor=current_user)
    except TaskGraphError as exc:
        raise _raise(exc) from exc
    return serialize_tasks(db, [task])[0]


@router.post("/cross-department-tasks/{task_id}/transfer")
def transfer_task_endpoint(
    payload: TransferTaskRequest,
    task_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Hand a task to another department. Loops and repeated transfers are stopped (409)."""
    task = _load_task(db, task_id, lock=True)
    grievance = _load_grievance(db, task.grievance_id)
    _require_owner_access(current_user, task, grievance)
    try:
        result = transfer_task(
            db,
            task=task,
            actor=current_user,
            to_department_id=payload.to_department_id.strip(),
            reason=payload.reason,
        )
    except TaskGraphError as exc:
        raise _raise(exc) from exc
    if result.blocked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": result.transfer.outcome_detail,
                "outcome": result.transfer.outcome,
                "transfer_id": result.transfer.transfer_id,
                "senior_officer_alerted": True,
            },
        )
    return {
        "task": serialize_tasks(db, [result.task])[0],
        "transfer": serialize_transfer(result.transfer),
    }


@router.get("/cross-department-tasks/{task_id}/transfers")
def list_task_transfers_endpoint(
    task_id: str = Path(..., min_length=1, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Hand-off history of a task (oldest first), including blocked attempts."""
    task = _load_task(db, task_id)
    grievance = _load_grievance(db, task.grievance_id)
    if not _can_read_graph(db, current_user, grievance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    rows, total = list_task_transfers(db, task.subtask_id, limit=limit, offset=offset)
    return {
        "items": [serialize_transfer(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.patch("/tasks/{task_id}/status")
def update_task_status_endpoint(
    payload: TaskStatusRequest,
    task_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start or complete a task; refused while prerequisite tasks are unfinished."""
    task = _load_task(db, task_id, lock=True)
    grievance = _load_grievance(db, task.grievance_id)
    _require_owner_access(current_user, task, grievance)
    try:
        update_task_status(db, task=task, new_status=payload.status, actor=current_user)
    except TaskGraphError as exc:
        raise _raise(exc) from exc
    return serialize_tasks(db, [task])[0]


@router.get("/grievances/{grievance_id}/transfers")
def list_grievance_transfers_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Hand-off history of every task of a grievance, for the timeline view."""
    grievance = _load_grievance(db, grievance_id)
    if not _can_read_graph(db, current_user, grievance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    rows, total = list_grievance_transfers(db, grievance.grievance_id, limit=limit, offset=offset)
    return {
        "items": [serialize_transfer(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


class PlanItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=32)
    department_id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=3, max_length=200)
    issue_summary: str = Field(min_length=3, max_length=2000)
    depends_on_keys: list[str] = Field(default_factory=list, max_length=8)
    depends_on_task_ids: list[str] = Field(default_factory=list, max_length=8)
    due_in_hours: int | None = Field(default=None, ge=1, le=24 * 180)
    is_required: bool = True


class ConfirmPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PlanItemRequest] = Field(min_length=1, max_length=8)


@router.post("/grievances/{grievance_id}/tasks/suggest")
def suggest_task_plan_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Propose department tasks and their order. Creates nothing; a human must confirm."""
    grievance = _load_grievance(db, grievance_id)
    _require_lead_access(current_user, grievance)
    return suggest_task_plan(db, grievance, actor=current_user)


@router.post("/grievances/{grievance_id}/tasks/confirm-plan", status_code=status.HTTP_201_CREATED)
def confirm_task_plan_endpoint(
    payload: ConfirmPlanRequest,
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OFFICER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create the reviewed plan atomically: every task and link, or none."""
    grievance = _load_grievance(db, grievance_id)
    _require_lead_access(current_user, grievance)
    now = utc_now()
    items: list[dict[str, Any]] = []
    for item in payload.items:
        data = item.model_dump()
        hours = data.pop("due_in_hours")
        data["due_at"] = now + timedelta(hours=hours) if hours is not None else None
        data["department_id"] = data["department_id"].strip()
        items.append(data)
    try:
        tasks = confirm_task_plan(db, grievance=grievance, actor=current_user, items=items)
    except TaskGraphError as exc:
        raise _raise(exc) from exc
    return {"created": serialize_tasks(db, tasks), "graph": _with_update_rights(build_task_graph(db, grievance.grievance_id), current_user, grievance)}


class EscalateOverdueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime | None = Field(
        default=None, description="Simulated clock for demos; must include a timezone."
    )

    @field_validator("as_of")
    @classmethod
    def _as_of_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("as_of must include a timezone.")
        return value


@router.post("/tasks/escalate-overdue")
def escalate_overdue_tasks_endpoint(
    payload: EscalateOverdueRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Escalate tasks past their deadline (once each): remind owners, alert senior officers."""
    escalated = escalate_overdue_tasks(
        db, actor=current_user, as_of=payload.as_of if payload else None
    )
    return {"escalated_count": len(escalated), "escalated": escalated}


class OfficerLevelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    officer_level: OfficerLevel | None


@router.patch("/officers/{user_id}/level")
def set_officer_level_endpoint(
    payload: OfficerLevelRequest,
    user_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Set an officer's seniority (duty, supervisor, senior). Used to target alerts."""
    target = db.get(User, user_id.strip())
    if target is None or target.role != UserRole.OFFICER.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Officer not found.")
    new_level = payload.officer_level.value if payload.officer_level else None
    previous = target.officer_level
    if previous != new_level:
        target.officer_level = new_level
        ensure_task_audit_schemas_registered()
        add_success_audit(
            db,
            action=OFFICER_LEVEL_CHANGED,
            actor_type=AuditActorType.ADMIN,
            actor_user_id=current_user.user_id,
            resource_type=AuditResourceType.USER,
            resource_id=target.user_id,
            metadata={
                "target_user_id": target.user_id,
                "from_level": previous,
                "to_level": new_level,
                "outcome_reason": "officer_level_changed",
            },
        )
        db.commit()
        db.refresh(target)
    return {"user_id": target.user_id, "officer_level": target.officer_level}


@router.get("/citizen/grievances/{grievance_id}/progress")
def citizen_task_progress_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    current_user: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Plain-language view of department steps for the citizen who filed the grievance."""
    grievance = db.get(Grievance, grievance_id.strip())
    if grievance is None or grievance.citizen_user_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    return build_citizen_progress(db, grievance)
