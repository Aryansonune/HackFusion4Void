"""Extension 3 upgrades: audit trail, senior alerts, overdue escalation, suggested plans, citizen view."""

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
import pytest

from app.core.security import hash_password
from app.models import SystemNotification, User, UserRole
from app.models.audit_log import AuditLog
from app.models.autonomous_routing import CrossDepartmentTask
from app.models.grievance import Grievance
from app.services.task_dependency_service import MAX_TRANSFER_ATTEMPTS_PER_HOUR, senior_officers_for
from tests.test_ext3_task_dependencies import (
    ELECTRICITY,
    LEAD,
    PW,
    ROADS,
    _create_task,
    _officer,
    _setup,
    routing_env,  # noqa: F401  (fixture re-export)
)
from tests.test_phase417_autonomous_routing import _auth, _submit_grievance

BASE = "/api/v1/routing"


def _audit_actions(routing_env) -> list[str]:
    with routing_env["session_factory"]() as db:
        rows = db.scalars(select(AuditLog).order_by(AuditLog.created_at.asc())).all()
        return [r.action for r in rows]


def _make_senior(routing_env, *, email: str, department_id: str, cleared: bool = False) -> User:
    with routing_env["session_factory"]() as db:
        user = _officer(db, email=email, department_id=department_id, cleared=cleared)
        user.officer_level = "senior"
        db.commit()
        db.refresh(user)
        return user


# ------------------------------------------------------------------------------ audit


def test_every_task_action_is_audited_without_personal_data(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    a = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Check fault")
    b = _create_task(
        client, admin, ctx["gid"], department_id=ROADS, title="Fix road", depends_on_task_ids=[a["task_id"]]
    )
    client.post(
        f"{BASE}/cross-department-tasks/{a['task_id']}/dependencies",
        headers=_auth(admin),
        json={"depends_on_task_id": b["task_id"]},
    )  # circular -> blocked
    client.patch(f"{BASE}/tasks/{a['task_id']}/status", headers=_auth(ctx["elec"]), json={"status": "ACKNOWLEDGED"})
    client.post(
        f"{BASE}/cross-department-tasks/{a['task_id']}/transfer",
        headers=_auth(ctx["elec"]),
        json={"to_department_id": LEAD, "reason": "Water issue."},
    )
    client.post(
        f"{BASE}/cross-department-tasks/{a['task_id']}/transfer",
        headers=_auth(ctx["lead"]),
        json={"to_department_id": ELECTRICITY, "reason": "Back again."},
    )  # loop -> blocked

    actions = _audit_actions(routing_env)
    for expected in (
        "TASK_CREATED",
        "TASK_DEPENDENCY_BLOCKED",
        "TASK_STATUS_CHANGED",
        "TASK_TRANSFERRED",
        "TASK_TRANSFER_BLOCKED",
    ):
        assert expected in actions, expected
    assert actions.count("TASK_CREATED") == 2

    with routing_env["session_factory"]() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action.like("TASK_%"))).all()
        for row in rows:
            assert row.resource_id == ctx["gid"]
            assert row.resource_type == "WORKFLOW"
            blob = f"{row.summary} {row.metadata_json}".lower()
            assert "@" not in blob and "password" not in blob
        blocked = [r for r in rows if r.action == "TASK_TRANSFER_BLOCKED"][0]
        assert blocked.metadata_json["outcome_reason"] == "circular_handoff_blocked"
        assert blocked.metadata_json["to_department_id"] == ELECTRICITY


def test_audit_rolls_back_with_failed_action(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    before = _audit_actions(routing_env).count("TASK_CREATED")
    resp = client.post(
        f"{BASE}/grievances/{ctx['gid']}/tasks",
        headers=_auth(admin),
        json={"department_id": "D999", "title": "Bad", "issue_summary": "Unknown department."},
    )
    assert resp.status_code == 422
    assert _audit_actions(routing_env).count("TASK_CREATED") == before


# --------------------------------------------------------------------- senior officers


def test_loop_alert_goes_to_senior_officer_not_admin_role(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    senior = _make_senior(routing_env, email="senior.d002@test.local", department_id=LEAD)
    task = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Inspect")
    client.post(
        f"{BASE}/cross-department-tasks/{task['task_id']}/transfer",
        headers=_auth(ctx["elec"]),
        json={"to_department_id": LEAD, "reason": "Water main."},
    )
    resp = client.post(
        f"{BASE}/cross-department-tasks/{task['task_id']}/transfer",
        headers=_auth(ctx["lead"]),
        json={"to_department_id": ELECTRICITY, "reason": "Return."},
    )
    assert resp.status_code == 409
    with routing_env["session_factory"]() as db:
        alerts = db.scalars(
            select(SystemNotification).where(SystemNotification.notification_type == "TRANSFER_LOOP_ALERT")
        ).all()
        assert [a.recipient_user_id for a in alerts] == [senior.user_id]
        assert all(a.recipient_role is None for a in alerts)


def test_protected_case_alerts_skip_uncleared_seniors(routing_env) -> None:
    ctx = _setup(routing_env)
    uncleared = _make_senior(routing_env, email="senior.uncleared@test.local", department_id=LEAD)
    cleared = _make_senior(
        routing_env, email="senior.cleared@test.local", department_id=LEAD, cleared=True
    )
    with routing_env["session_factory"]() as db:
        grievance = db.get(Grievance, ctx["gid"])
        assert {u.user_id for u in senior_officers_for(db, grievance)} == {
            uncleared.user_id,
            cleared.user_id,
        }
        grievance.policy_sensitive = True
        assert [u.user_id for u in senior_officers_for(db, grievance)] == [cleared.user_id]
        db.rollback()


def test_only_admin_sets_officer_level_and_it_is_audited(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    url = f"{BASE}/officers/{ctx['lead'].user_id}/level"
    assert client.patch(url, headers=_auth(ctx["lead"]), json={"officer_level": "senior"}).status_code == 403
    assert client.patch(url, headers=_auth(admin), json={"officer_level": "boss"}).status_code == 422
    ok = client.patch(url, headers=_auth(admin), json={"officer_level": "supervisor"})
    assert ok.status_code == 200 and ok.json()["officer_level"] == "supervisor"
    assert client.patch(
        f"{BASE}/officers/{routing_env['citizen'].user_id}/level",
        headers=_auth(admin),
        json={"officer_level": "duty"},
    ).status_code == 404
    assert "OFFICER_LEVEL_CHANGED" in _audit_actions(routing_env)


def test_database_rejects_officer_level_on_non_officer(routing_env) -> None:
    with routing_env["session_factory"]() as db:
        citizen = db.get(User, routing_env["citizen"].user_id)
        citizen.officer_level = "senior"
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# -------------------------------------------------------------------- overdue escalation


def test_overdue_task_escalates_once_and_alerts_owner_and_senior(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    senior = _make_senior(routing_env, email="senior.overdue@test.local", department_id=LEAD)
    late = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Late", due_in_hours=2)
    done = _create_task(client, admin, ctx["gid"], department_id=ROADS, title="Done", due_in_hours=2)
    client.patch(f"{BASE}/tasks/{done['task_id']}/status", headers=_auth(ctx["road"]), json={"status": "RESOLVED"})

    soon = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert client.post(f"{BASE}/tasks/escalate-overdue", headers=_auth(admin), json={"as_of": soon}).json()[
        "escalated_count"
    ] == 0

    future = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    first = client.post(f"{BASE}/tasks/escalate-overdue", headers=_auth(admin), json={"as_of": future})
    assert first.status_code == 200
    assert [e["task_id"] for e in first.json()["escalated"]] == [late["task_id"]]
    again = client.post(f"{BASE}/tasks/escalate-overdue", headers=_auth(admin), json={"as_of": future})
    assert again.json()["escalated_count"] == 0  # processed only once

    with routing_env["session_factory"]() as db:
        types = {
            (n.notification_type, n.recipient_user_id)
            for n in db.scalars(select(SystemNotification)).all()
            if n.notification_type.startswith("TASK_OVERDUE")
        }
        assert ("TASK_OVERDUE_REMINDER", ctx["elec"].user_id) in types
        assert ("TASK_OVERDUE_ESCALATION", senior.user_id) in types
        assert db.get(CrossDepartmentTask, done["task_id"]).overdue_escalated_at is None
    assert _audit_actions(routing_env).count("TASK_OVERDUE_ESCALATED") == 1


def test_escalation_endpoint_is_admin_only_and_needs_timezone(routing_env) -> None:
    client = routing_env["client"]
    ctx = _setup(routing_env)
    assert client.post(f"{BASE}/tasks/escalate-overdue", headers=_auth(ctx["lead"]), json={}).status_code == 403
    assert (
        client.post(
            f"{BASE}/tasks/escalate-overdue",
            headers=_auth(routing_env["admin"]),
            json={"as_of": "2030-01-01T00:00:00"},
        ).status_code
        == 422
    )


# ------------------------------------------------------------------------- hardening


def test_task_deadline_cannot_exceed_grievance_sla(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    with routing_env["session_factory"]() as db:
        sla = db.get(Grievance, ctx["gid"]).sla_due_at
    too_late = (sla + timedelta(days=1)).isoformat()
    resp = client.post(
        f"{BASE}/grievances/{ctx['gid']}/tasks",
        headers=_auth(admin),
        json={"department_id": ROADS, "title": "Too late", "issue_summary": "After SLA.", "due_at": too_late},
    )
    assert resp.status_code == 422
    assert "SLA" in resp.json()["detail"]


def test_transfer_attempts_are_rate_limited_and_history_is_paged(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    task = _create_task(client, admin, ctx["gid"], department_id=ELECTRICITY, title="Ping pong")
    tid = task["task_id"]
    url = f"{BASE}/cross-department-tasks/{tid}/transfer"
    assert client.post(url, headers=_auth(admin), json={"to_department_id": LEAD, "reason": "Move."}).status_code == 200
    for _ in range(MAX_TRANSFER_ATTEMPTS_PER_HOUR - 1):
        r = client.post(url, headers=_auth(admin), json={"to_department_id": ELECTRICITY, "reason": "Back."})
        assert r.status_code == 409
    over = client.post(url, headers=_auth(admin), json={"to_department_id": ELECTRICITY, "reason": "Back."})
    assert over.status_code == 429

    page = client.get(f"{BASE}/cross-department-tasks/{tid}/transfers?limit=3&offset=0", headers=_auth(admin)).json()
    assert page["total"] == MAX_TRANSFER_ATTEMPTS_PER_HOUR
    assert len(page["items"]) == 3 and page["limit"] == 3
    whole = client.get(f"{BASE}/grievances/{ctx['gid']}/transfers", headers=_auth(admin)).json()
    assert whole["total"] == MAX_TRANSFER_ATTEMPTS_PER_HOUR
    assert client.get(f"{BASE}/cross-department-tasks/{tid}/transfers?limit=0", headers=_auth(admin)).status_code == 422


# -------------------------------------------------------------------- suggested plan


def test_suggestion_creates_nothing_and_does_not_duplicate_existing_tasks(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    g = _submit_grievance(
        client,
        routing_env["citizen"],
        title="Pipe leak and damaged road near school",
        complaint_text="A water pipe is leaking badly and the road has a big pothole next to it.",
    )
    gid = g["grievance_id"]
    before = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(admin)).json()["tasks"]

    plan = client.post(f"{BASE}/grievances/{gid}/tasks/suggest", headers=_auth(admin)).json()
    assert plan["requires_human_confirmation"] is True
    assert plan["engine"] == "rule_based_v1"
    assert all(i["matched_terms"] for i in plan["items"])
    after = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(admin)).json()["tasks"]
    assert len(after) == len(before)  # nothing created by a suggestion
    # A department that already has an open task on this grievance is not proposed again.
    open_departments = {t["current_department_id"] for t in before if t["status"] != "RESOLVED"}
    assert not ({i["department_id"] for i in plan["items"]} & open_departments)
    assert "TASK_PLAN_SUGGESTED" in _audit_actions(routing_env)
    assert ctx["gid"]


def test_suggested_order_is_electrical_then_water_then_road(routing_env) -> None:
    ctx = _setup(routing_env)
    from app.services.task_suggestion_service import suggest_task_plan

    with routing_env["session_factory"]() as db:
        transient = Grievance(
            grievance_id=str(uuid.uuid4()),
            title="Exposed wire near leaking water pipe and broken road",
            complaint_text="Live wire hangs over a leaking water pipe; the road has a pothole and the drainage is blocked.",
            department_id="D005",
            policy_sensitive=False,
            policy_identity_hiding=False,
        )
        plan = suggest_task_plan(db, transient, actor=None)
    by_key = {i["key"]: i for i in plan["items"]}
    assert set(by_key) == {"electrical_safety", "water_repair", "road_restoration", "drainage_clearing"}
    assert by_key["electrical_safety"]["depends_on_keys"] == []
    assert by_key["water_repair"]["depends_on_keys"] == ["electrical_safety"]
    assert by_key["road_restoration"]["depends_on_keys"] == ["water_repair"]
    assert by_key["drainage_clearing"]["depends_on_keys"] == []  # runs in parallel
    assert ctx["gid"]


def test_confirmed_plan_builds_graph_with_correct_order(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    gid = ctx["gid"]
    resp = client.post(
        f"{BASE}/grievances/{gid}/tasks/confirm-plan",
        headers=_auth(admin),
        json={
            "items": [
                {"key": "road_restoration", "department_id": ROADS, "title": "Restore road",
                 "issue_summary": "After pipe work.", "depends_on_keys": ["water_repair"]},
                {"key": "water_repair", "department_id": ELECTRICITY, "title": "Make safe",
                 "issue_summary": "First.", "due_in_hours": 5},
            ]
        },
    )
    assert resp.status_code == 201, resp.text
    graph = resp.json()["graph"]
    titles = {t["title"]: t for t in graph["tasks"]}
    assert titles["Restore road"]["readiness"] == "BLOCKED"
    assert titles["Make safe"]["readiness"] == "READY"
    assert "TASK_PLAN_CONFIRMED" in _audit_actions(routing_env)


def test_confirmed_plan_is_all_or_nothing(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    gid = ctx["gid"]

    def count() -> int:
        return len(client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(admin)).json()["tasks"])

    start = count()
    bad_dept = client.post(
        f"{BASE}/grievances/{gid}/tasks/confirm-plan",
        headers=_auth(admin),
        json={"items": [
            {"key": "first", "department_id": ROADS, "title": "Valid one", "issue_summary": "ok ok"},
            {"key": "second", "department_id": "D999", "title": "Bad dept", "issue_summary": "bad bad"},
        ]},
    )
    assert bad_dept.status_code == 422
    loop = client.post(
        f"{BASE}/grievances/{gid}/tasks/confirm-plan",
        headers=_auth(admin),
        json={"items": [
            {"key": "aaa", "department_id": ROADS, "title": "A task", "issue_summary": "aaa", "depends_on_keys": ["bbb"]},
            {"key": "bbb", "department_id": ELECTRICITY, "title": "B task", "issue_summary": "bbb", "depends_on_keys": ["aaa"]},
        ]},
    )
    assert loop.status_code == 409
    unknown = client.post(
        f"{BASE}/grievances/{gid}/tasks/confirm-plan",
        headers=_auth(admin),
        json={"items": [{"key": "zzz", "department_id": ROADS, "title": "Z task", "issue_summary": "zzz", "depends_on_keys": ["nope"]}]},
    )
    assert unknown.status_code == 422
    assert count() == start


def test_plan_endpoints_respect_roles(routing_env) -> None:
    client = routing_env["client"]
    ctx = _setup(routing_env)
    url = f"{BASE}/grievances/{ctx['gid']}/tasks/suggest"
    assert client.post(url, headers=_auth(routing_env["citizen"])).status_code == 403
    assert client.post(url, headers=_auth(ctx["other"])).status_code == 403


# ------------------------------------------------------------------------ citizen view


def test_citizen_sees_plain_language_progress_without_internals(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    pipe = _create_task(client, admin, ctx["gid"], department_id=LEAD, title="Repair burst pipe")
    _create_task(
        client, admin, ctx["gid"], department_id=ROADS, title="Repair road surface",
        depends_on_task_ids=[pipe["task_id"]],
    )
    resp = client.get(f"{BASE}/citizen/grievances/{ctx['gid']}/progress", headers=_auth(routing_env["citizen"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_steps"] == 2 and body["completed_steps"] == 0
    assert body["steps"][0]["status"] == "READY"
    assert body["steps"][1]["status_text"] == "Waiting for step 1 to finish"
    assert body["steps"][1]["waiting_on_steps"] == [1]
    assert body["steps"][0]["waiting_on_steps"] == []
    assert body["steps"][0]["department"] == "Water Supply Department"
    assert "assigned_officer_user_id" not in str(body)
    assert ctx["lead"].user_id not in str(body)

    client.patch(f"{BASE}/tasks/{pipe['task_id']}/status", headers=_auth(ctx["lead"]), json={"status": "RESOLVED"})
    after = client.get(f"{BASE}/citizen/grievances/{ctx['gid']}/progress", headers=_auth(routing_env["citizen"])).json()
    assert after["completed_steps"] == 1
    assert after["steps"][1]["status"] == "READY"


def test_citizen_progress_hides_details_for_protected_cases_and_other_citizens(routing_env) -> None:
    client = routing_env["client"]
    admin = routing_env["admin"]
    sensitive = _submit_grievance(
        client,
        routing_env["citizen"],
        category_id="C010",
        title="Exposed wire hazard",
        complaint_text="An exposed live wire is hanging low across the footpath.",
    )
    gid = sensitive["grievance_id"]
    _create_task(client, admin, gid, department_id=ROADS, title="Sensitive internal title")
    with routing_env["session_factory"]() as db:
        stranger = User(
            user_id=str(uuid.uuid4()), email="stranger@test.local", full_name="Stranger",
            password_hash=hash_password(PW), role=UserRole.CITIZEN.value, is_active=True, token_version=1,
        )
        db.add(stranger)
        db.commit()
        db.refresh(stranger)
    body = client.get(f"{BASE}/citizen/grievances/{gid}/progress", headers=_auth(routing_env["citizen"])).json()
    step = body["steps"][-1]
    assert step["title"] is None and step["department"] is None
    assert "Sensitive internal title" not in str(body)
    assert client.get(f"{BASE}/citizen/grievances/{gid}/progress", headers=_auth(stranger)).status_code == 404
    assert client.get(f"{BASE}/citizen/grievances/{gid}/progress", headers=_auth(admin)).status_code == 403


def test_confirming_plan_makes_existing_open_task_wait_for_new_step(routing_env) -> None:
    """Live-demo case: a Public Works task already exists; the electrical step must come first."""
    client = routing_env["client"]
    admin = routing_env["admin"]
    ctx = _setup(routing_env)
    g = _submit_grievance(
        client,
        routing_env["citizen"],
        title="Live wire over the footpath near the bus stop",
        complaint_text=(
            "A live electrical wire is hanging low over the footpath near the bus stop "
            "and sparks when it rains. Children walk here every day."
        ),
    )
    gid = g["grievance_id"]
    with routing_env["session_factory"]() as db:
        row = db.get(Grievance, gid)
        row.status = "ASSIGNED"
        row.department_id = ELECTRICITY
        db.commit()
    tasks = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(admin)).json()["tasks"]
    road = next((t for t in tasks if t["current_department_id"] == ROADS and t["status"] != "RESOLVED"), None)
    if road is None:
        created = client.post(
            f"{BASE}/grievances/{gid}/tasks",
            headers=_auth(admin),
            json={"department_id": ROADS, "title": "Coordinate with Public Works", "issue_summary": "Footpath."},
        )
        assert created.status_code == 201, created.text
        tasks = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(admin)).json()["tasks"]
        road = next(t for t in tasks if t["current_department_id"] == ROADS)
    road_id = road["subtask_id"]
    assert not any(t["current_department_id"] == ELECTRICITY for t in tasks)

    plan = client.post(f"{BASE}/grievances/{gid}/tasks/suggest", headers=_auth(admin)).json()
    electrical = next(i for i in plan["items"] if i["key"] == "electrical_safety")
    assert [h["task_id"] for h in electrical["holds_existing_tasks"]] == [road_id]

    resp = client.post(
        f"{BASE}/grievances/{gid}/tasks/confirm-plan",
        headers=_auth(admin),
        json={"items": [{k: electrical[k] for k in ("key", "department_id", "title", "issue_summary")}]},
    )
    assert resp.status_code == 201, resp.text
    by_dept = {t["current_department_id"]: t for t in resp.json()["graph"]["tasks"]}
    assert by_dept[ELECTRICITY]["readiness"] == "READY"
    assert by_dept[ROADS]["readiness"] == "BLOCKED"
    assert by_dept[ROADS]["depends_on_task_ids"] == [by_dept[ELECTRICITY]["subtask_id"]]

    # The existing task cannot be started until the electrical step is complete.
    blocked = client.patch(
        f"{BASE}/tasks/{road_id}/status", headers=_auth(admin), json={"status": "ACKNOWLEDGED"}
    )
    assert blocked.status_code == 409

    # An Electricity officer may act on the electrical step but not on Public Works' step.
    view = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_auth(ctx["elec"])).json()["tasks"]
    rights = {t["current_department_id"]: t["can_update"] for t in view}
    assert rights[ELECTRICITY] is True and rights[ROADS] is False
    denied = client.patch(
        f"{BASE}/tasks/{road_id}/status", headers=_auth(ctx["elec"]), json={"status": "ACKNOWLEDGED"}
    )
    assert denied.status_code == 403
