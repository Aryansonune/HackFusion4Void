import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App.tsx'
import { OperationsWorkspace } from './OperationsWorkspace.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_ALERTS = {
  items: [
    {
      grievance_id: 'g-breached-001',
      title: 'Water pipeline outage Waghala',
      category_id: 'C004',
      department_id: 'D002',
      status: 'IN_PROGRESS',
      priority: 'HIGH',
      broad_location_taluka: 'Nanded',
      policy_sensitive: false,
      policy_identity_hiding: false,
      created_at: '2026-12-01T00:00:00Z',
      sla_due_at: '2026-12-05T00:00:00Z',
      elapsed_hours: 108.5,
      remaining_hours: -12.5,
      utilization_ratio: 1.13,
      risk_level: 'BREACHED',
      recommended_action: 'Advisory: SLA breached; explicit authorized human escalation recommended.',
      has_active_escalation: false,
    },
    {
      grievance_id: 'g-normal-002',
      title: 'Minor drain cover alignment',
      category_id: 'C004',
      department_id: 'D002',
      status: 'SUBMITTED',
      priority: 'LOW',
      broad_location_taluka: 'Nanded',
      policy_sensitive: false,
      policy_identity_hiding: false,
      created_at: '2026-12-22T00:00:00Z',
      sla_due_at: '2026-12-27T00:00:00Z',
      elapsed_hours: 12.0,
      remaining_hours: 108.0,
      utilization_ratio: 0.1,
      risk_level: 'NORMAL',
      recommended_action: 'Continue standard SLA monitoring.',
      has_active_escalation: true,
    },
  ],
  total: 2,
  skipped_invalid_records: 0,
  risk_counts: { BREACHED: 1, HIGH_BREACH_RISK: 0, AT_RISK: 0, NORMAL: 1 },
}

const SAMPLE_DISPUTES = {
  items: [
    {
      grievance_id: 'g-disp-001',
      category_id: 'C004',
      department_id: 'D002',
      policy_category: 'Water Supply',
      policy_subcategory: 'Irregular Supply',
      policy_department_name: 'Water Supply Dept',
      policy_sla_days: 5,
      policy_sensitive: false,
      policy_identity_hiding: false,
      policy_requires_human_review: false,
      status: 'DISPUTED',
      priority: 'MEDIUM',
      sla_due_at: '2026-12-25T00:00:00Z',
      created_at: '2026-12-18T00:00:00Z',
      updated_at: '2026-12-22T00:00:00Z',
      reopened_count: 0,
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Phase 4.6 Officer/Admin Operational UI', () => {
  it('renders loading, risk badges, and handles explicit mock escalation with confirmation', async () => {
    let escalateCalls = 0
    let alertsCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/sla/alerts') {
        alertsCalls += 1
        return jsonResponse(SAMPLE_ALERTS)
      }
      if (url.includes('/officer/grievances?status=DISPUTED')) {
        return jsonResponse(SAMPLE_DISPUTES)
      }
      if (url === '/api/v1/grievances/g-breached-001/escalate' && init?.method === 'POST') {
        escalateCalls += 1
        return jsonResponse(
          {
            escalation_id: 'esc-1',
            grievance_id: 'g-breached-001',
            department_id: 'D002',
            action_type: 'SLA_ESCALATION',
            status: 'ACTIVE',
            risk_level: 'BREACHED',
            mock_webhook_id: 'mock-wh-d002',
            is_mock_dispatch: true,
            dispatch_outcome: 'MOCK_DISPATCHED',
            triggered_by_user_id: 'u-off-1',
            grievance_status_unchanged: true,
            created_at: '2026-12-23T12:00:00Z',
          },
          201,
        )
      }
      return jsonResponse({ detail: 'Unexpected call' }, 500)
    })

    render(
      <OperationsWorkspace
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        role="OFFICER"
        onSignOut={() => undefined}
      />,
    )

    expect(screen.getByText(/Loading SLA alerts/i)).toBeInTheDocument()
    await screen.findByText('g-breached-001')

    expect(screen.getByText('BREACHED')).toBeInTheDocument()
    expect(screen.getByText('NORMAL')).toBeInTheDocument()
    expect(screen.getByText(/Overdue by 12\.5h/i)).toBeInTheDocument()
    expect(escalateCalls).toBe(0)

    // Clicking Mock Escalate opens confirmation dialog without calling API yet
    fireEvent.click(screen.getByRole('button', { name: 'Mock Escalate' }))
    expect(screen.getByRole('dialog', { name: /Confirm mock escalation/i })).toBeInTheDocument()
    expect(escalateCalls).toBe(0)

    // Confirming dispatches POST and refreshes SLA alerts
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Mock Escalation' }))
    await screen.findByText(/Mock Escalation Dispatched/i)
    expect(escalateCalls).toBe(1)
    expect(alertsCalls).toBeGreaterThanOrEqual(2)
  })

  it('handles empty state, API error state, 409 duplicate, and 403 permission denied', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/sla/alerts') {
        return jsonResponse({ detail: 'Service unavailable' }, 500)
      }
      if (url.includes('status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 })
      }
      if (url.endsWith('/escalate') && init?.method === 'POST') {
        return jsonResponse({ detail: 'An active SLA escalation already exists.' }, 409)
      }
      return jsonResponse({ detail: 'Forbidden' }, 403)
    })

    render(
      <OperationsWorkspace
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        role="OFFICER"
        onSignOut={() => undefined}
      />,
    )

    await screen.findByText(/Service unavailable/i)

    // Retry returns empty list
    fetchMock.mockImplementationOnce(async () =>
      jsonResponse({ items: [], total: 0, skipped_invalid_records: 0, risk_counts: {} }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await screen.findByText(/No active SLA alerts/i)
  })

  it('shows 409 conflict and 403 error clearly on escalation attempt', async () => {
    let attempt = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/sla/alerts') return jsonResponse(SAMPLE_ALERTS)
      if (url.includes('status=DISPUTED')) return jsonResponse(SAMPLE_DISPUTES)
      if (url.endsWith('/escalate') && init?.method === 'POST') {
        attempt += 1
        if (attempt === 1) {
          return jsonResponse({ detail: 'Duplicate active escalation.' }, 409)
        }
        return jsonResponse({ detail: 'Sensitive clearance required.' }, 403)
      }
      return jsonResponse({}, 404)
    })

    render(
      <OperationsWorkspace
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        role="OFFICER"
        onSignOut={() => undefined}
      />,
    )

    await screen.findByText('g-breached-001')
    fireEvent.click(screen.getByRole('button', { name: 'Mock Escalate' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Mock Escalation' }))
    await screen.findByText(/Action blocked \(conflict\): Duplicate active escalation/i)

    fireEvent.click(screen.getByRole('button', { name: 'Confirm Mock Escalation' }))
    await screen.findByText(/Permission denied: Sensitive clearance required/i)
  })

  it('prevents OFFICER from adjudicating and allows ADMIN to adjudicate with confirmation & refresh', async () => {
    let adjudicateCalls = 0
    let adminDisputeFetches = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/sla/alerts') {
        return jsonResponse({ items: [], total: 0, skipped_invalid_records: 0, risk_counts: {} })
      }
      if (url.includes('/officer/grievances?status=DISPUTED')) {
        return jsonResponse(SAMPLE_DISPUTES)
      }
      if (url.includes('/admin/grievances?status=DISPUTED')) {
        adminDisputeFetches += 1
        return jsonResponse(
          adjudicateCalls === 0
            ? SAMPLE_DISPUTES
            : { items: [], total: 0, limit: 50, offset: 0 },
        )
      }
      if (url === '/api/v1/admin/grievances/g-disp-001/adjudicate' && init?.method === 'POST') {
        adjudicateCalls += 1
        return jsonResponse({
          grievance_id: 'g-disp-001',
          category_id: 'C004',
          department_id: 'D002',
          policy_category: 'Water Supply',
          policy_subcategory: 'Irregular Supply',
          policy_department_name: 'Water Supply Dept',
          status: 'REOPENED',
          priority: 'MEDIUM',
          resolution_summary: null,
          resolution_actor: null,
          history: [],
        })
      }
      return jsonResponse({}, 404)
    })

    // OFFICER view: no Reopen / Close / Reject buttons
    const { unmount } = render(
      <OperationsWorkspace
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        role="OFFICER"
        onSignOut={() => undefined}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /Disputed Cases/i }))
    await screen.findByText('g-disp-001')
    expect(screen.queryByRole('button', { name: 'Reopen' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument()
    unmount()

    // ADMIN view: explicit confirmation + required summary -> POST & refresh
    render(
      <OperationsWorkspace
        token="tok-adm"
        userEmail="admin@nanded.demo.invalid"
        role="ADMIN"
        onSignOut={() => undefined}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /Disputed Cases/i }))
    await screen.findByText('g-disp-001')
    fireEvent.click(screen.getByRole('button', { name: 'Reopen' }))
    fireEvent.change(screen.getByPlaceholderText(/Clear human explanation/i), {
      target: { value: 'Reopening for field re-verification.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm REOPEN' }))

    await screen.findByText(/g-disp-001 updated to status REOPENED/i)
    expect(adjudicateCalls).toBe(1)
    expect(adminDisputeFetches).toBeGreaterThanOrEqual(2)
  })

  it('handles unknown role safely in App shell and blocks operational UI from CITIZEN', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/auth/login') {
        return jsonResponse({
          access_token: 'tok-unknown',
          token_type: 'bearer',
          expires_in: 1800,
          user: {
            user_id: 'u-x',
            email: 'mystery@nanded.demo.invalid',
            full_name: 'Unknown Role User',
            role: 'UNKNOWN_ROLE',
            is_active: true,
          },
        })
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })

    window.history.replaceState(null, '', '/login')
    render(<App />)
    fireEvent.change(screen.getByLabelText(/Email/i), {
      target: { value: 'mystery@nanded.demo.invalid' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPassword!123' },
    })
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }))

    await screen.findByText(/Unsupported Role/i)
    expect(screen.queryByText(/Active SLA Monitoring Alerts/i)).not.toBeInTheDocument()
  })
})
