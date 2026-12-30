"""Extension 3: suggested task plan for a grievance, confirmed by a human officer.

The engine is a transparent rule set (the same keyword approach as the existing
autonomous routing). It only *proposes* department tasks and the order they must
happen in, with the matched words as evidence. Nothing is created until an officer
reviews the plan and confirms it; the officer may edit, drop or add items.

Typical field logic encoded here: make an electrical hazard safe before pipe work,
and finish underground pipe work before the road is restored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.autonomous_routing import CrossDepartmentTask
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance
from app.models.user import User
from app.services.autonomous_routing_service import (
    _ELECTRICAL_HAZARD_KEYWORDS,
    _ROAD_KEYWORDS,
    _SANITATION_KEYWORDS,
    _WATER_KEYWORDS,
)
from app.services.task_audit import TASK_PLAN_CONFIRMED, TASK_PLAN_SUGGESTED, record_task_event
from app.services.task_dependency_service import (
    TASK_OPEN,
    TASK_RESOLVED,
    TaskGraphError,
    add_dependency,
    create_task,
)

ENGINE_NAME = "rule_based_v1"
MAX_PLAN_ITEMS = 8
_KEY_RE = re.compile(r"^[a-z0-9_]{2,32}$")


@dataclass(frozen=True)
class _Rule:
    key: str
    department_id: str
    title: str
    summary: str
    keywords: tuple[str, ...]
    # prerequisite rules in order of preference; the first one present is the dependency
    after: tuple[str, ...]
    rationale: str


_RULES: tuple[_Rule, ...] = (
    _Rule(
        key="electrical_safety",
        department_id="D005",
        title="Make the electrical hazard safe",
        summary="Isolate or repair the exposed or faulty electrical equipment before other crews work nearby.",
        keywords=_ELECTRICAL_HAZARD_KEYWORDS,
        after=(),
        rationale="Electrical hazards must be made safe before other crews work in the area.",
    ),
    _Rule(
        key="water_repair",
        department_id="D002",
        title="Repair the water pipeline or leakage",
        summary="Locate and repair the leaking or damaged water line and restore supply.",
        keywords=_WATER_KEYWORDS,
        after=("electrical_safety",),
        rationale="Pipe work follows electrical safety clearance when both are reported.",
    ),
    _Rule(
        key="drainage_clearing",
        department_id="D003",
        title="Clear the drainage or waste problem",
        summary="Clear blocked drains, waste or dumping reported at the location.",
        keywords=_SANITATION_KEYWORDS,
        after=(),
        rationale="Sanitation work does not depend on other crews and can run in parallel.",
    ),
    _Rule(
        key="road_restoration",
        department_id="D001",
        title="Restore the road surface",
        summary="Repair the road, footpath or pothole once underground work in the area is finished.",
        keywords=_ROAD_KEYWORDS,
        after=("water_repair", "electrical_safety"),
        rationale="The road should be restored only after pipe or electrical work is done, to avoid digging it up again.",
    ),
)


def _matched_terms(text: str, keywords: tuple[str, ...]) -> list[str]:
    return [kw for kw in keywords if kw in text]


def _existing_open_by_rule(db: Session, grievance: Grievance) -> dict[str, CrossDepartmentTask]:
    """Not-yet-started tasks already on the grievance that match a rule's department and wording."""
    text = f"{grievance.title} {grievance.complaint_text}".lower()
    open_by_dept: dict[str, CrossDepartmentTask] = {}
    for task in db.scalars(
        select(CrossDepartmentTask).where(
            CrossDepartmentTask.grievance_id == grievance.grievance_id,
            CrossDepartmentTask.status == TASK_OPEN,
        )
    ).all():
        dept = task.current_department_id or task.secondary_department_id
        if dept:
            open_by_dept.setdefault(dept, task)
    return {
        rule.key: open_by_dept[rule.department_id]
        for rule in _RULES
        if rule.department_id in open_by_dept and _matched_terms(text, rule.keywords)
    }


def _hold_links(
    created_keys: set[str], existing_open: dict[str, CrossDepartmentTask]
) -> list[tuple[str, CrossDepartmentTask]]:
    """(new item key, existing open task) pairs: the existing task must wait for the new one."""
    links: list[tuple[str, CrossDepartmentTask]] = []
    for rule in _RULES:
        task = existing_open.get(rule.key)
        if task is None:
            continue
        for prerequisite in rule.after:
            if prerequisite in created_keys:
                links.append((prerequisite, task))
                break
            if prerequisite in existing_open:
                break
    return links


def suggest_task_plan(db: Session, grievance: Grievance, *, actor: User | None) -> dict[str, Any]:
    """Return a proposed plan. Creates no tasks; records that a suggestion was made."""
    text = f"{grievance.title} {grievance.complaint_text}".lower()
    existing = list(
        db.scalars(
            select(CrossDepartmentTask).where(
                CrossDepartmentTask.grievance_id == grievance.grievance_id,
                CrossDepartmentTask.status != TASK_RESOLVED,
            )
        ).all()
    )
    existing_by_dept = {
        (t.current_department_id or t.secondary_department_id): t.subtask_id for t in existing
    }
    names = {d.department_id: d.department_name for d in db.scalars(select(DepartmentDirectory)).all()}

    matched: dict[str, tuple[_Rule, list[str]]] = {}
    for rule in _RULES:
        terms = _matched_terms(text, rule.keywords)
        if terms:
            matched[rule.key] = (rule, terms)

    # Departments that already have an open task are not proposed again; later rules link to them.
    existing_key_task: dict[str, str] = {}
    suggested_keys: set[str] = set()
    items: list[dict[str, Any]] = []
    for key, (rule, terms) in matched.items():
        if rule.department_id in existing_by_dept:
            existing_key_task[key] = existing_by_dept[rule.department_id]
        elif rule.department_id not in names:
            continue
        else:
            suggested_keys.add(key)
    for key, (rule, terms) in matched.items():
        if key not in suggested_keys:
            continue
        # Depend on the nearest prerequisite step only; earlier steps already precede it.
        depends_keys: list[str] = []
        depends_existing: list[str] = []
        for prerequisite in rule.after:
            if prerequisite in suggested_keys:
                depends_keys.append(prerequisite)
                break
            if prerequisite in existing_key_task:
                depends_existing.append(existing_key_task[prerequisite])
                break
        items.append(
            {
                "key": key,
                "department_id": rule.department_id,
                "department_name": names.get(rule.department_id),
                "title": rule.title,
                "issue_summary": rule.summary,
                "depends_on_keys": depends_keys,
                "depends_on_task_ids": depends_existing,
                "matched_terms": terms[:5],
                "rationale": rule.rationale,
            }
        )

    holds: dict[str, list[dict[str, str | None]]] = {}
    for prerequisite_key, held in _hold_links(suggested_keys, _existing_open_by_rule(db, grievance)):
        holds.setdefault(prerequisite_key, []).append(
            {"task_id": held.subtask_id, "title": held.title}
        )
    for item in items:
        item["holds_existing_tasks"] = holds.get(item["key"], [])

    record_task_event(
        db,
        action=TASK_PLAN_SUGGESTED,
        actor=actor,
        grievance=grievance,
        reason="plan_suggested",
        item_count=len(items),
    )
    db.commit()
    return {
        "grievance_id": grievance.grievance_id,
        "engine": ENGINE_NAME,
        "requires_human_confirmation": True,
        "notice": "Suggestion only. No task is created until an officer confirms the plan.",
        "items": items,
    }


def _topological_order(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key = {i["key"]: i for i in items}
    for item in items:
        for dep in item["depends_on_keys"]:
            if dep == item["key"] or dep not in by_key:
                raise TaskGraphError(422, f"Plan item '{item['key']}' depends on unknown item '{dep}'.")
    ordered: list[dict[str, Any]] = []
    done: set[str] = set()
    pending = list(items)
    while pending:
        progressed = False
        for item in list(pending):
            if all(dep in done for dep in item["depends_on_keys"]):
                ordered.append(item)
                done.add(item["key"])
                pending.remove(item)
                progressed = True
        if not progressed:
            raise TaskGraphError(409, "Circular dependency rejected: the plan contains a loop.")
    return ordered


def confirm_task_plan(
    db: Session,
    *,
    grievance: Grievance,
    actor: User,
    items: list[dict[str, Any]],
) -> list[CrossDepartmentTask]:
    """Create every plan item (all or nothing) after an officer has reviewed it."""
    if not items:
        raise TaskGraphError(422, "The plan has no items.")
    if len(items) > MAX_PLAN_ITEMS:
        raise TaskGraphError(422, f"A plan may have at most {MAX_PLAN_ITEMS} items.")
    keys = [i["key"] for i in items]
    if len(set(keys)) != len(keys) or any(not _KEY_RE.match(k) for k in keys):
        raise TaskGraphError(422, "Plan item keys must be unique, lowercase and 2-32 characters.")
    ordered = _topological_order(items)

    created: dict[str, CrossDepartmentTask] = {}
    try:
        for item in ordered:
            prereq_ids = [created[k].subtask_id for k in item["depends_on_keys"]]
            prereq_ids.extend(item.get("depends_on_task_ids") or [])
            created[item["key"]] = create_task(
                db,
                grievance=grievance,
                actor=actor,
                department_id=item["department_id"],
                title=item["title"],
                issue_summary=item["issue_summary"],
                due_at=item.get("due_at"),
                is_required=item.get("is_required", True),
                depends_on_task_ids=prereq_ids,
                commit=False,
            )
        # Tasks already open on the grievance (e.g. auto-routed) must wait for the new steps they follow.
        for prerequisite_key, held in _hold_links(set(created), _existing_open_by_rule(db, grievance)):
            add_dependency(
                db, task=held, depends_on=created[prerequisite_key], actor=actor, commit=False
            )
        record_task_event(
            db,
            action=TASK_PLAN_CONFIRMED,
            actor=actor,
            grievance=grievance,
            reason="plan_confirmed",
            item_count=len(created),
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    for task in created.values():
        db.refresh(task)
    return [created[i["key"]] for i in ordered]


__all__ = [
    "ENGINE_NAME",
    "MAX_PLAN_ITEMS",
    "confirm_task_plan",
    "suggest_task_plan",
]
