"""Seed a ready-to-present Extension 3 demo scenario into the local SQLite database.

Scenario (one citizen complaint, three departments):
  * Water Supply (D002) must repair the burst pipe.
  * Electricity (D005) inspects the streetlight in parallel.
  * Public Works (D001) restores the road, but only AFTER the pipe repair.
  * A hand-off loop (Electricity -> Water -> Electricity) is attempted and stopped,
    and the senior officer is alerted.
  * One task is already past its deadline so overdue escalation can be shown live.

Refuses to run on anything but SQLite. Run from ``backend/``::

    GRS_DB_MODE=sqlite python -m app.cli.seed_ext3_demo
"""

from datetime import timedelta
import sys
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.cli import init_sqlite_dev
from app.config import settings
from app.core.security import create_access_token
from app.db.session import create_db_engine, create_session_factory, require_database_url
from app.db.types import utc_now
from app.main import app
from app.models import User
from app.models.autonomous_routing import CrossDepartmentTask

BASE = "/api/v1/routing"


def _headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.user_id,
        role=user.role,
        token_version=user.token_version,
        secret_key=settings.jwt_secret_key or "",
    )
    return {"Authorization": f"Bearer {token}"}


def main() -> int:
    db_url = require_database_url()
    if not db_url.startswith("sqlite:///"):
        print("REFUSED: seed_ext3_demo only runs against sqlite:/// databases.", file=sys.stderr)
        return 1
    if init_sqlite_dev.main() != 0:
        return 1

    engine = create_db_engine(db_url)
    factory = create_session_factory(engine)
    try:
        with factory() as db:
            users = {
                u.email: u
                for u in db.scalars(select(User).where(User.email.like("%@local.test"))).all()
            }
        citizen = users["citizen@local.test"]
        admin = users["admin@local.test"]
        water = users["shrikant.d002@local.test"]
        electric = users["elec.d005@local.test"]

        client = TestClient(app)
        resp = client.post(
            "/api/v1/grievances",
            headers={**_headers(citizen), "Idempotency-Key": str(uuid.uuid4())},
            json={
                "category_id": "C003",
                "title": "Burst water pipe has flooded the road near the school",
                "complaint_text": (
                    "A water pipe burst this morning and the leak has flooded the road in front "
                    "of the school. The streetlight on the corner also flickers."
                ),
                "input_language": "en",
                "broad_location_taluka": "Nanded",
                "broad_location_locality": "Ward 4",
                "confirm_submission": True,
            },
        )
        if resp.status_code != 201:
            print(f"Could not submit the demo grievance: {resp.status_code} {resp.text}", file=sys.stderr)
            return 1
        gid = resp.json()["grievance_id"]

        graph = client.get(f"{BASE}/grievances/{gid}/tasks", headers=_headers(admin)).json()
        have = {t["current_department_id"] for t in graph["tasks"]}

        def add(department_id: str, title: str, summary: str, hours: int, after: list[str]) -> dict:
            r = client.post(
                f"{BASE}/grievances/{gid}/tasks",
                headers=_headers(admin),
                json={
                    "department_id": department_id,
                    "title": title,
                    "issue_summary": summary,
                    "due_in_hours": hours,
                    "depends_on_task_ids": after,
                },
            )
            r.raise_for_status()
            return r.json()

        pipe = next(
            (t for t in graph["tasks"] if t["current_department_id"] == "D002"),
            None,
        ) or add("D002", "Repair the burst water pipe", "Isolate and repair the burst main.", 6, [])
        light = add(
            "D005", "Inspect and fix the streetlight", "Check the flickering streetlight on the corner.", 4, []
        )
        if "D001" not in have:
            add(
                "D001",
                "Restore the road surface",
                "Repair the road only after the pipe work is finished.",
                10,
                [pipe["task_id"]],
            )
        else:
            road = next(t for t in graph["tasks"] if t["current_department_id"] == "D001")
            client.post(
                f"{BASE}/cross-department-tasks/{road['task_id']}/dependencies",
                headers=_headers(admin),
                json={"depends_on_task_id": pipe["task_id"]},
            )

        # Hand-off loop: Electricity -> Water works once, the way back is stopped.
        first = client.post(
            f"{BASE}/cross-department-tasks/{light['task_id']}/transfer",
            headers=_headers(electric),
            json={"to_department_id": "D002", "reason": "Looks like a water-line issue."},
        )
        loop = client.post(
            f"{BASE}/cross-department-tasks/{light['task_id']}/transfer",
            headers=_headers(water),
            json={"to_department_id": "D005", "reason": "Sending it back."},
        )

        # One task that is already overdue, so escalation can be triggered live.
        with factory() as db:
            overdue = db.get(CrossDepartmentTask, light["task_id"])
            overdue.due_at = utc_now() - timedelta(hours=2)
            db.commit()

        print("\nExtension 3 demo scenario ready")
        print(f"  Grievance ID : {gid}")
        print(f"  Tasks        : {len(client.get(f'{BASE}/grievances/{gid}/tasks', headers=_headers(admin)).json()['tasks'])}")
        print(f"  Hand-off 1   : HTTP {first.status_code} (applied)")
        print(f"  Hand-off 2   : HTTP {loop.status_code} (loop blocked, senior officer alerted)")
        print("\nLogins (local only)")
        print("  Admin    admin@local.test / LocalAdminPass!123")
        print("  Citizen  citizen@local.test / LocalCitizenPass!123")
        print("  Officers shrikant.d002@local.test, pwd.d001@local.test, elec.d005@local.test,")
        print("           senior.d002@local.test (senior)  / LocalOfficerPass!123")
        print("\nTry next")
        print("  1. Open the grievance as admin: the graph shows what can start and what waits.")
        print("  2. Try to resolve the road task: it is refused until the pipe repair is done.")
        print(f"  3. POST {BASE}/tasks/escalate-overdue as admin: the overdue streetlight escalates once.")
        print("  4. Log in as the citizen: the plain-language progress view shows the steps.")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
