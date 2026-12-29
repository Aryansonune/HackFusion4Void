import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  confirmTaskPlan,
  escalateOverdueTasks,
  fetchGrievanceTransfers,
  fetchTaskGraph,
  setDepartmentTaskStatus,
  suggestTaskPlan,
  transferDepartmentTask,
  type DepartmentTask,
  type SuggestedPlan,
  type TaskGraph,
  type TaskReadiness,
  type TaskTransferItem,
} from '../../api/routingClient.ts'
import './taskGraph.css'

const READINESS_LABEL: Record<TaskReadiness, string> = {
  READY: 'Can start now',
  BLOCKED: 'Waiting',
  IN_PROGRESS: 'In progress',
  COMPLETED: 'Completed',
}

const READINESS_MARK: Record<TaskReadiness, string> = {
  READY: '▶',
  BLOCKED: '⏸',
  IN_PROGRESS: '◔',
  COMPLETED: '✓',
}

function formatWhen(iso: string | null): string {
  if (!iso) return 'No deadline'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return 'No deadline'
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(d)
}

function errorText(ex: unknown, fallback: string): string {
  return ex instanceof Error && ex.message ? ex.message : fallback
}

export function TaskDependencyPanel({
  token,
  grievanceId,
  role,
  onChanged,
}: {
  token: string
  grievanceId: string
  role: 'OFFICER' | 'ADMIN'
  onChanged?: () => void
}) {
  const [graph, setGraph] = useState<TaskGraph | null>(null)
  const [transfers, setTransfers] = useState<TaskTransferItem[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [handoverFor, setHandoverFor] = useState<string | null>(null)
  const [handoverDept, setHandoverDept] = useState('')
  const [handoverReason, setHandoverReason] = useState('')
  const [plan, setPlan] = useState<SuggestedPlan | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())

  const load = useCallback(async () => {
    try {
      const [g, t] = await Promise.all([
        fetchTaskGraph(token, grievanceId),
        fetchGrievanceTransfers(token, grievanceId).catch(() => [] as TaskTransferItem[]),
      ])
      setGraph(g)
      setTransfers(t)
      setError('')
    } catch (ex) {
      setError(errorText(ex, 'Could not load department tasks.'))
    } finally {
      setLoading(false)
    }
  }, [token, grievanceId])

  useEffect(() => {
    let active = true
    Promise.all([
      fetchTaskGraph(token, grievanceId),
      fetchGrievanceTransfers(token, grievanceId).catch(() => [] as TaskTransferItem[]),
    ])
      .then(([g, t]) => {
        if (!active) return
        setGraph(g)
        setTransfers(t)
        setError('')
      })
      .catch((ex: unknown) => {
        if (active) setError(errorText(ex, 'Could not load department tasks.'))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [token, grievanceId])

  const titleOf = useMemo(() => {
    const map = new Map<string, string>()
    graph?.tasks.forEach((t) => map.set(t.task_id, t.title || t.issue_summary))
    return (id: string) => map.get(id) ?? id.slice(0, 8)
  }, [graph])

  const taskLabel = titleOf

  async function run(action: () => Promise<void>, failure: string) {
    setBusy(true)
    setNotice('')
    try {
      await action()
      await load()
      onChanged?.()
    } catch (ex) {
      setNotice(errorText(ex, failure))
      await load()
    } finally {
      setBusy(false)
    }
  }

  function changeStatus(task: DepartmentTask, status: 'ACKNOWLEDGED' | 'RESOLVED') {
    void run(async () => {
      await setDepartmentTaskStatus(token, task.task_id, status)
    }, 'Could not update the task.')
  }

  function submitHandover(task: DepartmentTask) {
    const dept = handoverDept.trim().toUpperCase()
    const reason = handoverReason.trim()
    if (!dept || reason.length < 3) {
      setNotice('Enter the department ID and a short reason for the hand-over.')
      return
    }
    void run(async () => {
      await transferDepartmentTask(token, task.task_id, dept, reason)
      setHandoverFor(null)
      setHandoverDept('')
      setHandoverReason('')
    }, 'Hand-over was not allowed.')
  }

  async function handleSuggest() {
    setBusy(true)
    setNotice('')
    try {
      const result = await suggestTaskPlan(token, grievanceId)
      setPlan(result)
      setSelected(new Set(result.items.map((i) => i.key)))
    } catch (ex) {
      setNotice(errorText(ex, 'Could not suggest a plan.'))
    } finally {
      setBusy(false)
    }
  }

  function toggleItem(key: string) {
    if (!plan) return
    const next = new Set(selected)
    if (next.has(key)) {
      // Removing a step also removes steps that wait for it.
      const drop = new Set([key])
      let grew = true
      while (grew) {
        grew = false
        for (const item of plan.items) {
          if (!drop.has(item.key) && item.depends_on_keys.some((k) => drop.has(k))) {
            drop.add(item.key)
            grew = true
          }
        }
      }
      drop.forEach((k) => next.delete(k))
    } else {
      // Adding a step also adds the steps it waits for.
      const add = [key]
      while (add.length) {
        const k = add.pop() as string
        if (next.has(k)) continue
        next.add(k)
        plan.items.find((i) => i.key === k)?.depends_on_keys.forEach((d) => add.push(d))
      }
    }
    setSelected(next)
  }

  function confirmPlan() {
    if (!plan) return
    const items = plan.items
      .filter((i) => selected.has(i.key))
      .map((i) => ({
        key: i.key,
        department_id: i.department_id,
        title: i.title,
        issue_summary: i.issue_summary,
        depends_on_keys: i.depends_on_keys.filter((k) => selected.has(k)),
        depends_on_task_ids: i.depends_on_task_ids,
      }))
    if (items.length === 0) {
      setNotice('Select at least one step to create.')
      return
    }
    void run(async () => {
      await confirmTaskPlan(token, grievanceId, items)
      setPlan(null)
      setNotice(`Created ${items.length} department task${items.length === 1 ? '' : 's'}.`)
    }, 'Could not create the plan.')
  }

  function checkOverdue() {
    void run(async () => {
      const res = await escalateOverdueTasks(token)
      setNotice(
        res.escalated_count === 0
          ? 'No overdue tasks to escalate.'
          : `Escalated ${res.escalated_count} overdue task${res.escalated_count === 1 ? '' : 's'}; senior officers were alerted.`,
      )
    }, 'Could not check overdue tasks.')
  }

  if (loading) return <p className="tg-muted">Loading department tasks…</p>

  const tasks = graph?.tasks ?? []
  const blockedCount = graph?.blocked_task_ids.length ?? 0
  const readyCount = graph?.can_start_task_ids.length ?? 0
  const doneCount = graph?.completed_task_ids.length ?? 0

  return (
    <section className="tg" aria-label="Department tasks and dependencies">
      <header className="tg-head">
        <div>
          <h3 className="tg-title">Department tasks</h3>
          <p className="tg-muted">
            {tasks.length === 0
              ? 'No linked department tasks on this grievance.'
              : `${tasks.length} tasks · ${readyCount} can start now · ${blockedCount} waiting · ${doneCount} completed`}
          </p>
        </div>
        <div className="tg-actions">
          <button type="button" className="tg-btn" disabled={busy} onClick={() => void handleSuggest()}>
            Suggest task plan
          </button>
          {role === 'ADMIN' && (
            <button type="button" className="tg-btn" disabled={busy} onClick={checkOverdue}>
              Check overdue tasks
            </button>
          )}
        </div>
      </header>

      {graph && !graph.all_required_tasks_complete && (
        <p className="tg-rule" role="note">
          This grievance stays open until the {graph.open_required_task_count} required task
          {graph.open_required_task_count === 1 ? '' : 's'} below{' '}
          {graph.open_required_task_count === 1 ? 'is' : 'are'} complete.
        </p>
      )}
      {error && (
        <p className="tg-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="tg-notice" role="status">
          {notice}
        </p>
      )}

      {plan && (
        <div className="tg-plan" aria-label="Suggested task plan">
          <p className="tg-muted">
            <strong>Suggestion only.</strong> {plan.notice || 'Nothing is created until you confirm.'}
          </p>
          {plan.items.length === 0 ? (
            <p className="tg-muted">No further department tasks are suggested for this grievance.</p>
          ) : (
            <ul className="tg-list">
              {plan.items.map((item) => (
                <li key={item.key} className="tg-plan-item">
                  <label>
                    <input
                      type="checkbox"
                      checked={selected.has(item.key)}
                      onChange={() => toggleItem(item.key)}
                    />{' '}
                    <strong>{item.title}</strong> · {item.department_name ?? item.department_id}
                  </label>
                  <p className="tg-muted">{item.rationale}</p>
                  {item.depends_on_keys.length > 0 && (
                    <p className="tg-muted">
                      Starts after:{' '}
                      {item.depends_on_keys
                        .map((k) => plan.items.find((i) => i.key === k)?.title ?? k)
                        .join(', ')}
                    </p>
                  )}
                  {(item.holds_existing_tasks ?? []).length > 0 && (
                    <p className="tg-muted">
                      Will make this existing task wait for it:{' '}
                      {(item.holds_existing_tasks ?? []).map((t) => t.title ?? t.task_id).join(', ')}
                    </p>
                  )}
                  <p className="tg-muted">Matched in the complaint: {item.matched_terms.join(', ')}</p>
                </li>
              ))}
            </ul>
          )}
          <div className="tg-actions">
            {plan.items.length > 0 && (
              <button type="button" className="tg-btn tg-btn-primary" disabled={busy} onClick={confirmPlan}>
                Confirm and create selected
              </button>
            )}
            <button type="button" className="tg-btn" disabled={busy} onClick={() => setPlan(null)}>
              Dismiss
            </button>
          </div>
        </div>
      )}

      <ul className="tg-list" aria-label="Task list">
        {tasks.map((task) => {
          const waiting = task.waiting_on_task_ids.map((id) => titleOf(id))
          const done = task.readiness === 'COMPLETED'
          const locked = task.can_update === false
          const lockedNote = 'Only the department that owns this task (or an admin) can update it'
          return (
            <li key={task.task_id} className={`tg-task tg-${task.readiness.toLowerCase()}`}>
              <div className="tg-task-top">
                <strong>{task.title || task.issue_summary}</strong>
                <span className={`tg-badge tg-badge-${task.readiness.toLowerCase()}`}>
                  <span aria-hidden="true">{READINESS_MARK[task.readiness]}</span>{' '}
                  {READINESS_LABEL[task.readiness]}
                </span>
              </div>
              <p className="tg-muted">
                {task.current_department_id}
                {task.is_required ? '' : ' · optional'}
                {task.transfer_count > 0 ? ` · handed over ${task.transfer_count}×` : ''}
                {' · '}
                <span className={task.is_overdue ? 'tg-overdue' : undefined}>
                  {done ? `Done ${formatWhen(task.resolved_at)}` : `Due ${formatWhen(task.due_at)}`}
                  {task.is_overdue ? ' — OVERDUE' : ''}
                </span>
              </p>
              {waiting.length > 0 && (
                <p className="tg-waiting">Waiting for: {waiting.join(', ')}</p>
              )}
              {!done && locked && (
                <p className="tg-muted">Owned by {task.current_department_id}: only that department (or an admin) can update this step.</p>
              )}
              {!done && (
                <div className="tg-actions">
                  {task.status === 'OPEN' && (
                    <button
                      type="button"
                      className="tg-btn"
                      disabled={busy || locked || task.readiness === 'BLOCKED'}
                      title={
                        locked ? lockedNote : task.readiness === 'BLOCKED' ? 'Finish the earlier step first' : undefined
                      }
                      onClick={() => changeStatus(task, 'ACKNOWLEDGED')}
                    >
                      Start
                    </button>
                  )}
                  <button
                    type="button"
                    className="tg-btn"
                    disabled={busy || locked || task.readiness === 'BLOCKED'}
                    title={
                      locked ? lockedNote : task.readiness === 'BLOCKED' ? 'Finish the earlier step first' : undefined
                    }
                    onClick={() => changeStatus(task, 'RESOLVED')}
                  >
                    Mark complete
                  </button>
                  <button
                    type="button"
                    className="tg-btn"
                    disabled={busy || locked}
                    title={locked ? lockedNote : undefined}
                    onClick={() => setHandoverFor(handoverFor === task.task_id ? null : task.task_id)}
                  >
                    Hand over
                  </button>
                </div>
              )}
              {handoverFor === task.task_id && (
                <div className="tg-handover">
                  <label>
                    Department ID
                    <input
                      value={handoverDept}
                      maxLength={32}
                      placeholder="e.g. D002"
                      onChange={(e) => setHandoverDept(e.target.value)}
                    />
                  </label>
                  <label>
                    Reason
                    <input
                      value={handoverReason}
                      maxLength={1000}
                      placeholder="Why should another department take this?"
                      onChange={(e) => setHandoverReason(e.target.value)}
                    />
                  </label>
                  <button
                    type="button"
                    className="tg-btn tg-btn-primary"
                    disabled={busy}
                    onClick={() => submitHandover(task)}
                  >
                    Confirm hand-over
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>

      {transfers.length > 0 && (
        <div aria-label="Hand-off history">
          <h4 className="tg-subtitle">Hand-off history</h4>
          <ol className="tg-history">
            {transfers.map((t) => {
              const blocked = t.outcome !== 'APPLIED'
              return (
                <li key={t.transfer_id} className={blocked ? 'tg-history-blocked' : undefined}>
                  <strong>
                    {t.from_department_id} → {t.to_department_id}
                  </strong>{' '}
                  · {taskLabel(t.task_id)} · {formatWhen(t.created_at)}
                  <div className="tg-muted">{t.reason}</div>
                  {blocked && (
                    <div className="tg-stop">
                      {t.outcome === 'BLOCKED_LOOP'
                        ? 'Stopped: circular hand-off. A senior officer was alerted.'
                        : 'Stopped: transfer limit reached. A senior officer must decide.'}
                    </div>
                  )}
                </li>
              )
            })}
          </ol>
        </div>
      )}
    </section>
  )
}
