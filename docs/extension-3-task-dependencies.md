# Extension 3: Department dependencies and hand-off loops

One grievance can carry several linked department tasks. Each task has an owner,
a deadline and a status. The system shows which tasks can start now and which must wait.

## Data model (migration `0020_ext3_task_dependencies`)
- `cross_department_tasks` (existing) gains `title`, `current_department_id`, `due_at`,
  `is_required`, `resolved_at`, `overdue_escalated_at`. Existing rows are backfilled.
- `task_dependencies(task_id, depends_on_task_id)`: "task waits for prerequisite".
- `task_transfers`: append-only hand-off history. Blocked attempts are recorded too
  (`outcome` = `APPLIED`, `BLOCKED_LOOP`, `BLOCKED_LIMIT`).
- `users.officer_level` (`duty` / `supervisor` / `senior`, officers only, DB-enforced). Reused by Extension 7.

## Rules
| Rule | Behaviour |
|---|---|
| Parallel work | Tasks without unfinished prerequisites are `READY` and can start together. |
| Dependencies | A task with unfinished prerequisites is `BLOCKED`; acknowledging or resolving it returns 409. |
| Unblocking | When the last prerequisite resolves, the dependent task's owner gets a `TASK_UNBLOCKED` notification. |
| Circular dependency | Rejected with 409, nothing stored, senior officers alerted. |
| Hand-off loop (A to B to A) | Transfer to a department that already owned the task is refused (`BLOCKED_LOOP`). Ownership is unchanged and the attempt stays in history. |
| Repeated transfers | At most 3 applied transfers per task, then `BLOCKED_LIMIT`. At most 10 attempts per task per hour, then 429. |
| Senior alerts | Loop, limit and overdue alerts go to active **senior** officers (lead department first). Protected grievances only reach seniors cleared for sensitive cases. If no senior is eligible the ADMIN role is notified. |
| Grievance stays open | An officer cannot RESOLVE, and an admin cannot CLOSE, a grievance while a required task is open (409). `is_required=false` tasks do not hold it open. |
| Deadlines | A task deadline must be in the future and, while the grievance SLA is still running, not later than it. |
| Overdue escalation | `POST /tasks/escalate-overdue` (admin) escalates every unfinished task past its deadline **once**: the owner gets a reminder and senior officers are alerted. `as_of` provides a simulated clock for demos. Extension 7 builds the full multi-level chain on top of this. |
| Owners | Chosen from active officers of the department, preferring an available duty officer. Protected grievances only go to officers cleared for sensitive cases. |
| Concurrency | Task updates take a row lock on PostgreSQL (`SELECT ... FOR UPDATE`); SQLite already serialises writes. |

## Suggested task plan (AI-assisted, human-confirmed)
`POST /grievances/{id}/tasks/suggest` proposes department tasks and their order from the complaint text
(for example electrical safety, then pipe repair, then road restoration; independent work such as drainage runs in parallel).
It is a transparent rule set (`rule_based_v1`) that shows the matched words and the reason for each step.
It never creates anything. An officer reviews, edits and confirms with `POST /grievances/{id}/tasks/confirm-plan`,
which creates every task and link atomically (all or nothing). Departments that already have an open task are not proposed again.

## Audit trail
Every action writes an audit entry in the same transaction as the change: `TASK_CREATED`, `TASK_DEPENDENCY_ADDED`,
`TASK_DEPENDENCY_BLOCKED`, `TASK_STATUS_CHANGED`, `TASK_TRANSFERRED`, `TASK_TRANSFER_BLOCKED`, `TASK_OVERDUE_ESCALATED`,
`TASK_PLAN_SUGGESTED`, `TASK_PLAN_CONFIRMED`, `OFFICER_LEVEL_CHANGED`. Metadata holds ids, departments, statuses and a fixed
reason code only, with no names, emails or free text. Langfuse is not used here because the tracker is typed for LLM calls
and these actions are deterministic.

## API (`/api/v1/routing`)
- `GET  /grievances/{id}/tasks`: task graph (`can_start_task_ids`, `blocked_task_ids`, `waiting_on_task_ids`, ...)
- `POST /grievances/{id}/tasks`: create task (`department_id`, `title`, `issue_summary`, `due_at` or `due_in_hours`, `depends_on_task_ids`, `is_required`)
- `POST /grievances/{id}/tasks/suggest`, `POST /grievances/{id}/tasks/confirm-plan`
- `GET  /grievances/{id}/transfers` (paged hand-off timeline)
- `POST /cross-department-tasks/{id}/dependencies`, `POST .../transfer`, `GET .../transfers` (paged)
- `PATCH /tasks/{id}/status` (the older `PATCH /cross-department-tasks/{id}` follows the same rules)
- `POST /tasks/escalate-overdue` (admin), `PATCH /officers/{user_id}/level` (admin)
- `GET  /citizen/grievances/{id}/progress`: plain-language steps for the citizen who filed it. Officer ids and internal notes are never included; for protected grievances department names and task titles are hidden too.

Access: admins, or officers of the lead department or of an involved department.
Only the owning department can work or hand over a task.

## Frontend
- `TaskDependencyPanel`: task cards (can start now / waiting for X / in progress / completed), deadlines with overdue marking,
  hand-over form, hand-off history with stopped loops flagged, suggested plan review. Mounted in the admin grievance drawer
  and as a "Department tasks" tab in the officer case view.
- `CitizenTaskProgress`: citizen tracking page, English / Hindi / Marathi.

## Demo
```
cd backend
GRS_DB_MODE=sqlite python -m app.cli.seed_ext3_demo
```
Seeds one grievance with three departments: pipe repair and streetlight in parallel, road restoration waiting for the pipe,
a stopped hand-off loop with a senior-officer alert, and one overdue task to escalate live. Prints logins and next steps.

## Known limitations
- The suggestion engine is keyword rules, not an LLM. It can be swapped for an LLM later behind the same endpoints (keep human confirmation).
- Overdue escalation is a single level here; Extension 7 adds supervisor to senior chains and policy-driven hours.
- `frontend/src/components/officer/OfficerIdCard.tsx` imports `OfficerIdCard.css` but the file is `OfficerIDCard.css`.
  It works on macOS/Windows and fails on Linux (CI). Not changed here.

## Tests
`backend/tests/test_ext3_task_dependencies.py` and `backend/tests/test_ext3_enhancements.py`,
plus `TaskDependencyPanel.test.tsx` and `CitizenTaskProgress.test.tsx`. Two existing backend tests were adjusted because the
migration head moved from 0019 to 0020 (`test_audit_logs.py`, `test_phase418_refresh_tokens.py`).

## Plan confirmation and tasks that already exist

Auto-routing may already have created a task (for example Public Works) before an officer asks for a plan.
A suggested step that such a task must follow (electrical safety before road/footpath work) is shown with
"Will make this existing task wait for it". On confirmation the existing, not-yet-started task is linked to
the new step in the same transaction, so it becomes blocked until that step is complete. A task that has
already started is never re-linked.
