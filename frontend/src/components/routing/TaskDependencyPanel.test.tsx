import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TaskDependencyPanel } from './TaskDependencyPanel.tsx'

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const future = '2099-01-01T10:00:00+00:00'

function task(over: Record<string, unknown>) {
  return {
    grievance_id: 'g1',
    issue_summary: 'summary',
    status: 'OPEN',
    readiness: 'READY',
    can_start: true,
    waiting_on_task_ids: [],
    depends_on_task_ids: [],
    is_required: true,
    assigned_officer_user_id: null,
    due_at: future,
    is_overdue: false,
    resolved_at: null,
    transfer_count: 0,
    ...over,
  }
}

const GRAPH = {
  grievance_id: 'g1',
  tasks: [
    task({ task_id: 'pipe', title: 'Repair burst pipe', current_department_id: 'D002' }),
    task({
      task_id: 'road',
      title: 'Restore road surface',
      current_department_id: 'D001',
      readiness: 'BLOCKED',
      can_start: false,
      waiting_on_task_ids: ['pipe'],
      depends_on_task_ids: ['pipe'],
    }),
    task({ task_id: 'light', title: 'Fix streetlight', current_department_id: 'D005', is_overdue: true }),
  ],
  can_start_task_ids: ['pipe', 'light'],
  blocked_task_ids: ['road'],
  in_progress_task_ids: [],
  completed_task_ids: [],
  open_required_task_count: 3,
  all_required_tasks_complete: false,
}

const TRANSFERS = {
  items: [
    {
      transfer_id: 't1', task_id: 'light', grievance_id: 'g1', from_department_id: 'D005',
      to_department_id: 'D002', reason: 'Water line', outcome: 'APPLIED', outcome_detail: null,
      created_at: '2026-12-30T10:00:00+00:00',
    },
    {
      transfer_id: 't2', task_id: 'light', grievance_id: 'g1', from_department_id: 'D002',
      to_department_id: 'D005', reason: 'Send back', outcome: 'BLOCKED_LOOP', outcome_detail: 'loop',
      created_at: '2026-12-30T10:05:00+00:00',
    },
  ],
}

function stubFetch(extra?: (url: string, init?: RequestInit) => Response | undefined) {
  const calls: Array<{ url: string; method: string }> = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      calls.push({ url, method: init?.method ?? 'GET' })
      const custom = extra?.(url, init)
      if (custom) return custom
      if (url.endsWith('/grievances/g1/tasks')) return json(GRAPH)
      if (url.endsWith('/grievances/g1/transfers')) return json(TRANSFERS)
      return json({}, 404)
    }),
  )
  return calls
}

describe('TaskDependencyPanel', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('shows what can start, what waits and why', async () => {
    stubFetch()
    render(<TaskDependencyPanel token="t" grievanceId="g1" role="ADMIN" />)

    expect(await screen.findByText(/3 tasks · 2 can start now · 1 waiting · 0 completed/)).toBeInTheDocument()
    expect(screen.getByText('Waiting for: Repair burst pipe')).toBeInTheDocument()
    expect(screen.getByText(/stays open until the 3 required tasks/)).toBeInTheDocument()
    expect(screen.getByText(/OVERDUE/)).toBeInTheDocument()

    const roadCard = screen.getByText('Restore road surface').closest('li') as HTMLElement
    const buttons = Array.from(roadCard.querySelectorAll('button'))
    const start = buttons.find((b) => b.textContent === 'Start') as HTMLButtonElement
    const complete = buttons.find((b) => b.textContent === 'Mark complete') as HTMLButtonElement
    expect(start.disabled).toBe(true)
    expect(complete.disabled).toBe(true)

    const pipeCard = screen.getByText('Repair burst pipe', { selector: 'strong' }).closest('li') as HTMLElement
    const pipeStart = Array.from(pipeCard.querySelectorAll('button')).find((b) => b.textContent === 'Start') as HTMLButtonElement
    expect(pipeStart.disabled).toBe(false)
  })

  it('marks stopped hand-offs clearly in the history', async () => {
    stubFetch()
    render(<TaskDependencyPanel token="t" grievanceId="g1" role="OFFICER" />)
    expect(await screen.findByText(/Stopped: circular hand-off\. A senior officer was alerted\./)).toBeInTheDocument()
    expect(screen.getByText('D005 → D002')).toBeInTheDocument()
  })

  it('creates nothing from a suggestion until the officer confirms, and keeps order consistent', async () => {
    const plan = {
      grievance_id: 'g1',
      engine: 'rule_based_v1',
      requires_human_confirmation: true,
      notice: 'Suggestion only. No task is created until an officer confirms the plan.',
      items: [
        { key: 'water_repair', department_id: 'D002', department_name: 'Water Supply Department', title: 'Repair pipe', issue_summary: 'x', depends_on_keys: [], depends_on_task_ids: [], matched_terms: ['pipe'], rationale: 'r1' },
        { key: 'road_restoration', department_id: 'D001', department_name: 'Public Works Department', title: 'Restore road', issue_summary: 'y', depends_on_keys: ['water_repair'], depends_on_task_ids: [], matched_terms: ['road'], rationale: 'r2' },
      ],
    }
    const calls = stubFetch((url, init) => {
      if (url.endsWith('/tasks/suggest')) return json(plan)
      if (url.endsWith('/tasks/confirm-plan') && init?.method === 'POST') {
        return json({ created: [], graph: GRAPH }, 201)
      }
      return undefined
    })
    render(<TaskDependencyPanel token="t" grievanceId="g1" role="OFFICER" />)
    await screen.findByText(/3 tasks/)

    fireEvent.click(screen.getByRole('button', { name: 'Suggest task plan' }))
    expect((await screen.findAllByText(/Suggestion only/)).length).toBeGreaterThan(0)
    expect(calls.some((c) => c.url.endsWith('/confirm-plan'))).toBe(false)

    // Removing the prerequisite also removes the step that waits for it.
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[]
    fireEvent.click(boxes[0])
    expect(boxes[0].checked).toBe(false)
    expect(boxes[1].checked).toBe(false)
    // Re-adding the dependent brings its prerequisite back.
    fireEvent.click(boxes[1])
    expect(boxes[0].checked).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Confirm and create selected' }))
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/confirm-plan') && c.method === 'POST')).toBe(true))
  })

  it('shows the reason when a hand-over is refused', async () => {
    stubFetch((url, init) => {
      if (url.includes('/transfer') && init?.method === 'POST') {
        return json({ detail: { message: 'Circular hand-off detected: D005 already handled this task.', outcome: 'BLOCKED_LOOP' } }, 409)
      }
      return undefined
    })
    render(<TaskDependencyPanel token="t" grievanceId="g1" role="OFFICER" />)
    await screen.findByText(/3 tasks/)
    const pipeCard = screen.getByText('Repair burst pipe', { selector: 'strong' }).closest('li') as HTMLElement
    fireEvent.click(Array.from(pipeCard.querySelectorAll('button')).find((b) => b.textContent === 'Hand over') as HTMLElement)
    fireEvent.change(screen.getByPlaceholderText('e.g. D002'), { target: { value: 'd005' } })
    fireEvent.change(screen.getByPlaceholderText(/Why should another department/), { target: { value: 'Not ours' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm hand-over' }))
    expect(await screen.findByText(/Circular hand-off detected/)).toBeInTheDocument()
  })

  it('offers the overdue check to administrators only', async () => {
    stubFetch()
    const { unmount } = render(<TaskDependencyPanel token="t" grievanceId="g1" role="OFFICER" />)
    await screen.findByText(/3 tasks/)
    expect(screen.queryByRole('button', { name: 'Check overdue tasks' })).toBeNull()
    unmount()
    render(<TaskDependencyPanel token="t" grievanceId="g1" role="ADMIN" />)
    expect(await screen.findByRole('button', { name: 'Check overdue tasks' })).toBeInTheDocument()
  })
})
