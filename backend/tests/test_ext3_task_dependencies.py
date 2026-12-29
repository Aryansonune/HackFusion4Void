"""Extension 3: department dependencies, parallel work, blocking and hand-off loop tests."""

from pathlib import Path
import uuid

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import hash_password
from app.models import (
    CrossDepartmentTask,
    OfficerRoutingProfile,
    SystemNotification,
    TaskDependency,
    TaskTransfer,
    User,
    UserRole,
)
from app.services.task_dependency_service import pick_department_owner
from tests.test_phase417_autonomous_routing import (  # noqa: F401  (fixture re-export)
    _auth,
    _make_alembic_config,
    _submit_grievance,
    routing_env,
)

PW = "StrongTestPass!123"
LEAD = "D002"  # Water Supply: lead department for the demo grievance
ELECTRICITY = "D005"
ROADS = "D001"


def _officer(db, *, email: str, department_id: str, cleared: bool = False, duty: bool = False) -> User:
    user = User(
        user_id=str(uuid.uuid4()),
        email=email,
        full_name=f"Officer {email.split('@')[0]}",
        password_hash=hash_password(PW),
        role=UserRole.OFFICER.value,
        department_id=department_id,
        can_handle_sensitive=cleared,
        is_active=True,
        token_version=1,
    )
    db.add(user)
    db.flush()
    if duty:
        db.add(OfficerRoutingProfile(user_id=user.user_id, is_available=True, is_designated_duty_officer=True))
    return user


def _setup(routing_env) -> dict:
    """Water-leak grievance auto-assigned to the D002 lead officer, plus officers elsewhere."""
    sf = routing_env["session_factory"]
    with sf() as db:
        lead = _officer(db, email="lead.d002@test.local", department_id=LEAD, duty=True)
        elec = _officer(db, email="elec.d005@test.local", department_id=ELECTRICITY, duty=True)
        road = _officer(db, email="road.d001@test.local", department_id=ROADS, duty=True)
        other = _officer(db, email="other.d004@test.local", department_id="D004")
        db.commit()
        for u in (lead, elec, road, other):
            db.refresh(u)
    grievance = _submit_grievance(
        routing_env["client"],
        routing_env["citizen"],
        title="Burst water pipe in the lane",
        complaint_text="A water pipe has burst and water keeps flowing out in the lane near the temple.",
    )
    assert grievance["status"] == "ASSIGNED"
    assert grievance["department_id"] == LEAD
    return {
        "gid": grievance["grievance_id"],
        "lead": lead,
        "elec": elec,
        "road": road,
        "other": other,
    }


def _create_task(client: TestClient, user: User, gid: str, **body) -> dict:
    payload = {
        "title": body.pop("title", "Department task"),
        "issue_summary": body.pop("issue_summary", "Work needed on site."),
        **body,
    }
    resp = client.post(f"/api/v1/routing/grievances/{gid}/tasks", headers=_auth(user), json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _demo_graph(routing_env, ctx: dict) -> dict:
    """Pipe repair (water), streetlight check (electricity), road repair waits for the pipe."""
    client = routing_env["client"]
    admin = routing_env["admin"]
    pipe = _create_task(client, admin, ctx["gid"], department_id=LEAD, title="Repair burst pipe")
    light = _create_task(
        client, admin, ctx["gid"], department_id=ELECTRICITY, title="Inspect streetlight"
    )
    road = _create_task(
        client,
        admin,
        ctx["gid"],
        department_id=ROADS,
        title="Repair road surface",
        depends_on_task_ids=[pipe["task_id"]],
    )
    return {"pipe": pipe, "light": light, "road": road}


def test_parallel_tasks_start_while_dependent_task_waits(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    tasks = _demo_graph(routing_env, ctx)

    graph = client.get(f"/api/v1/routing/grievances/{ctx['gid']}/tasks", headers=_auth(admin)).json()
    assert set(graph["can_start_task_ids"]) == {tasks["pipe"]["task_id"], tasks["light"]["task_id"]}
    assert graph["blocked_task_ids"] == [tasks["road"]["task_id"]]
    by_id = {t["task_id"]: t for t in graph["tasks"]}
    road = by_id[tasks["road"]["task_id"]]
    assert road["readiness"] == "BLOCKED"
    assert road["can_start"] is False
    assert road["waiting_on_task_ids"] == [tasks["pipe"]["task_id"]]
    assert graph["all_required_tasks_complete"] is False
    assert graph["open_required_task_count"] == 3


def test_every_task_has_owner_deadline_and_status(routing_env) -> None:
    ctx = _setup(routing_env)
    tasks = _demo_graph(routing_env, ctx)
    assert tasks["pipe"]["assigned_officer_user_id"] == ctx["lead"].user_id
    assert tasks["light"]["assigned_officer_user_id"] == ctx["elec"].user_id
    assert tasks["road"]["assigned_officer_user_id"] == ctx["road"].user_id
    for task in tasks.values():
        assert task["due_at"] is not None
        assert task["status"] == "OPEN"
        assert task["current_department_id"] in {LEAD, ELECTRICITY, ROADS}


def test_blocked_task_cannot_start_until_prerequisite_is_resolved(routing_env) -> None:
    client: TestClient = routing_env["client"]
    ctx = _setup(routing_env)
    tasks = _demo_graph(routing_env, ctx)
    road_id, pipe_id = tasks["road"]["task_id"], tasks["pipe"]["task_id"]

    for new_status in ("ACKNOWLEDGED", "RESOLVED"):
        resp = client.patch(
            f"/api/v1/routing/tasks/{road_id}/status",
            headers=_auth(ctx["road"]),
            json={"status": new_status},
        )
        assert resp.status_code == 409, resp.text
        assert "waiting for prerequisite" in resp.json()["detail"]

    # The older endpoint used by the existing UI follows the same rule.
    legacy = client.patch(
        f"/api/v1/routing/cross-department-tasks/{road_id}",
        headers=_auth(ctx["road"]),
        json={"status": "RESOLVED"},
    )
    assert legacy.status_code == 409

    ok = client.patch(
        f"/api/v1/routing/tasks/{pipe_id}/status",
        headers=_auth(ctx["lead"]),
        json={"status": "RESOLVED"},
    )
    assert ok.status_code == 200
    assert ok.json()["resolved_at"] is not None

    graph = client.get(
        f"/api/v1/routing/grievances/{ctx['gid']}/tasks", headers=_auth(routing_env["admin"])
    ).json()
    assert road_id in graph["can_start_task_ids"]
    assert pipe_id in graph["completed_task_ids"]

    started = client.patch(
        f"/api/v1/routing/tasks/{road_id}/status",
        headers=_auth(ctx["road"]),
        json={"status": "ACKNOWLEDGED"},
    )
    assert started.status_code == 200
    assert started.json()["readiness"] == "IN_PROGRESS"

    # The road officer is told the moment the prerequisite finished.
    with routing_env["session_factory"]() as db:
        unblocked = db.scalars(
            select(SystemNotification).where(
                SystemNotification.notification_type == "TASK_UNBLOCKED",
                SystemNotification.recipient_user_id == ctx["road"].user_id,
            )
        ).all()
        assert len(unblocked) == 1


def test_circular_dependency_is_rejected_and_not_stored(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    a = _create_task(client, admin, ctx["gid"], department_id=LEAD, title="Task A")
    b = _create_task(
        client,
        admin,
        ctx["gid"],
        department_id=ELECTRICITY,
        title="Task B",
        depends_on_task_ids=[a["task_id"]],
    )
    loop = client.post(
        f"/api/v1/routing/cross-department-tasks/{a['task_id']}/dependencies",
        headers=_auth(admin),
        json={"depends_on_task_id": b["task_id"]},
    )
    assert loop.status_code == 409
    assert "Circular" in loop.json()["detail"]

    selfref = client.post(
        f"/api/v1/routing/cross-department-tasks/{a['task_id']}/dependencies",
        headers=_auth(admin),
        json={"depends_on_task_id": a["task_id"]},
    )
    assert selfref.status_code == 409

    with routing_env["session_factory"]() as db:
        links = db.scalars(select(TaskDependency)).all()
        assert [(link.task_id, link.depends_on_task_id) for link in links] == [
            (b["task_id"], a["task_id"])
        ]


def test_handoff_loop_a_to_b_to_a_is_stopped_and_senior_alerted(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    task = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Inspect fault")
    tid = task["task_id"]

    first = client.post(
        f"/api/v1/routing/cross-department-tasks/{tid}/transfer",
        headers=_auth(ctx["elec"]),
        json={"to_department_id": LEAD, "reason": "Fault is in the water main."},
    )
    assert first.status_code == 200, first.text
    assert first.json()["task"]["current_department_id"] == LEAD
    assert first.json()["task"]["assigned_officer_user_id"] == ctx["lead"].user_id

    looped = client.post(
        f"/api/v1/routing/cross-department-tasks/{tid}/transfer",
        headers=_auth(ctx["lead"]),
        json={"to_department_id": ELECTRICITY, "reason": "Send it back."},
    )
    assert looped.status_code == 409
    detail = looped.json()["detail"]
    assert detail["outcome"] == "BLOCKED_LOOP"
    assert detail["senior_officer_alerted"] is True
    assert "Circular hand-off" in detail["message"]

    # Task stayed with its current owner and the whole history is preserved.
    history = client.get(
        f"/api/v1/routing/cross-department-tasks/{tid}/transfers", headers=_auth(admin)
    ).json()
    assert [(h["from_department_id"], h["to_department_id"], h["outcome"]) for h in history["items"]] == [
        (ELECTRICITY, LEAD, "APPLIED"),
        (LEAD, ELECTRICITY, "BLOCKED_LOOP"),
    ]
    graph = client.get(f"/api/v1/routing/grievances/{ctx['gid']}/tasks", headers=_auth(admin)).json()
    assert graph["tasks"][0]["current_department_id"] == LEAD
    assert graph["tasks"][0]["transfer_count"] == 1

    with routing_env["session_factory"]() as db:
        alerts = db.scalars(
            select(SystemNotification).where(
                SystemNotification.notification_type == "TRANSFER_LOOP_ALERT"
            )
        ).all()
        assert len(alerts) == 1
        assert alerts[0].recipient_role == UserRole.ADMIN.value


def test_repeated_transfers_hit_limit_and_alert(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    task = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Hot potato")
    tid = task["task_id"]
    for dept in (LEAD, ROADS, "D003"):
        resp = client.post(
            f"/api/v1/routing/cross-department-tasks/{tid}/transfer",
            headers=_auth(admin),
            json={"to_department_id": dept, "reason": "Not our area."},
        )
        assert resp.status_code == 200, resp.text
    blocked = client.post(
        f"/api/v1/routing/cross-department-tasks/{tid}/transfer",
        headers=_auth(admin),
        json={"to_department_id": "D004", "reason": "One more try."},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["outcome"] == "BLOCKED_LIMIT"
    with routing_env["session_factory"]() as db:
        rows = db.scalars(select(TaskTransfer).where(TaskTransfer.task_id == tid)).all()
        assert sorted(r.outcome for r in rows) == ["APPLIED", "APPLIED", "APPLIED", "BLOCKED_LIMIT"]
        task_row = db.get(CrossDepartmentTask, tid)
        assert task_row.current_department_id == "D003"


def test_grievance_stays_open_until_required_tasks_complete(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    required = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Required")
    optional = _create_task(
        client, admin, ctx["gid"], department_id=ROADS, title="Nice to have", is_required=False
    )

    resolve = {"target_status": "RESOLVED", "resolution_summary": "Pipe repaired and tested."}
    blocked = client.post(
        f"/api/v1/officer/grievances/{ctx['gid']}/transition",
        headers=_auth(ctx["lead"]),
        json=resolve,
    )
    assert blocked.status_code == 409
    assert "required department task" in blocked.json()["detail"]

    done = client.patch(
        f"/api/v1/routing/tasks/{required['task_id']}/status",
        headers=_auth(ctx["elec"]),
        json={"status": "RESOLVED"},
    )
    assert done.status_code == 200

    # The unfinished optional task does not hold the grievance open.
    assert optional["is_required"] is False
    resolved = client.post(
        f"/api/v1/officer/grievances/{ctx['gid']}/transition",
        headers=_auth(ctx["lead"]),
        json=resolve,
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "RESOLVED"

    late = client.post(
        f"/api/v1/routing/grievances/{ctx['gid']}/tasks",
        headers=_auth(admin),
        json={"department_id": ROADS, "title": "Too late", "issue_summary": "Added after resolution."},
    )
    assert late.status_code == 409


def test_access_control_and_input_validation(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    ctx = _setup(routing_env)
    tasks = _demo_graph(routing_env, ctx)
    gid = ctx["gid"]
    base = {"title": "Check", "issue_summary": "Please check."}

    # Unrelated department: cannot shape or read the graph.
    assert (
        client.post(
            f"/api/v1/routing/grievances/{gid}/tasks",
            headers=_auth(ctx["other"]),
            json={"department_id": ROADS, **base},
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/routing/grievances/{gid}/tasks", headers=_auth(ctx["other"])).status_code == 403
    # Citizens are rejected outright.
    assert (
        client.get(
            f"/api/v1/routing/grievances/{gid}/tasks", headers=_auth(routing_env["citizen"])
        ).status_code
        == 403
    )
    # Only the owning department may work or hand over a task.
    pipe_id = tasks["pipe"]["task_id"]
    assert (
        client.patch(
            f"/api/v1/routing/tasks/{pipe_id}/status",
            headers=_auth(ctx["elec"]),
            json={"status": "ACKNOWLEDGED"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/routing/cross-department-tasks/{pipe_id}/transfer",
            headers=_auth(ctx["road"]),
            json={"to_department_id": ROADS, "reason": "Take this."},
        ).status_code
        == 403
    )
    # Validation: unknown department, past deadline, both deadlines, unknown prerequisite.
    def post(body: dict):
        return client.post(f"/api/v1/routing/grievances/{gid}/tasks", headers=_auth(admin), json=body)

    assert post({"department_id": "D999", **base}).status_code == 422
    assert post({"department_id": ROADS, "due_at": "2020-01-01T00:00:00+00:00", **base}).status_code == 422
    assert post({"department_id": ROADS, "due_at": "2099-01-01T00:00:00", **base}).status_code == 422
    assert (
        post({"department_id": ROADS, "due_in_hours": 5, "due_at": "2099-01-01T00:00:00+00:00", **base}).status_code
        == 422
    )
    assert post({"department_id": ROADS, "depends_on_task_ids": ["nope"], **base}).status_code == 422
    # A task already completed cannot be reopened or moved.
    client.patch(
        f"/api/v1/routing/tasks/{pipe_id}/status", headers=_auth(ctx["lead"]), json={"status": "RESOLVED"}
    )
    assert (
        client.patch(
            f"/api/v1/routing/tasks/{pipe_id}/status", headers=_auth(ctx["lead"]), json={"status": "OPEN"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/routing/cross-department-tasks/{pipe_id}/transfer",
            headers=_auth(admin),
            json={"to_department_id": ROADS, "reason": "Too late."},
        ).status_code
        == 409
    )


def test_protected_case_tasks_go_only_to_cleared_officers(routing_env) -> None:
    ctx = _setup(routing_env)
    with routing_env["session_factory"]() as db:
        uncleared = _officer(db, email="uncleared.d003@test.local", department_id="D003")
        db.commit()
        assert pick_department_owner(db, department_id="D003", protected=True) is None
        assert pick_department_owner(db, department_id="D003", protected=False).user_id == uncleared.user_id
        cleared = _officer(db, email="cleared.d003@test.local", department_id="D003", cleared=True)
        db.commit()
        assert pick_department_owner(db, department_id="D003", protected=True).user_id == cleared.user_id
    assert ctx["gid"]


def test_auto_created_cross_department_task_gets_owner_deadline_and_blocks_closure(routing_env) -> None:
    client: TestClient = routing_env["client"]
    admin: User = routing_env["admin"]
    sf = routing_env["session_factory"]
    with sf() as db:
        water = _officer(db, email="water.duty@test.local", department_id=LEAD, duty=True)
        _officer(db, email="elec.cleared@test.local", department_id=ELECTRICITY, cleared=True, duty=True)
        db.commit()
        db.refresh(water)
    g = _submit_grievance(
        client,
        routing_env["citizen"],
        title="Leaking water pipe near exposed electrical wire",
        complaint_text="Water pipeline leaking directly onto an exposed wire where children walk.",
        locality="Shivaji Nagar",
    )
    graph = client.get(f"/api/v1/routing/grievances/{g['grievance_id']}/tasks", headers=_auth(admin)).json()
    assert len(graph["tasks"]) == 1
    auto = graph["tasks"][0]
    assert auto["created_by_actor"] == "AI_SYSTEM"
    assert auto["current_department_id"] == LEAD
    assert auto["assigned_officer_user_id"] == water.user_id
    assert auto["due_at"] is not None
    assert auto["is_required"] is True
    assert graph["all_required_tasks_complete"] is False


def test_migration_upgrades_and_downgrades_cleanly(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'ext3_migration.db').as_posix()}"
    cfg = _make_alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0019_phase418_refresh_tokens")
    command.upgrade(cfg, "head")
