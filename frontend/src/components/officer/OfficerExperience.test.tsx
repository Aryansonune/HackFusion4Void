import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OperationsWorkspace } from '../OperationsWorkspace.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_QUEUE = [
  {
    grievance_id: 'g-q-101',
    policy_category: 'Water Supply',
    department_id: 'WATER_SUPPLY',
    status: 'ASSIGNED',
    priority: 'HIGH',
    sla_due_at: '2026-12-26T10:00:00Z',
    created_at: '2026-12-25T08:00:00Z',
  },
  {
    grievance_id: 'g-q-102',
    policy_category: 'Road Repair',
    department_id: 'ROADS',
    status: 'IN_PROGRESS',
    priority: 'MEDIUM',
    sla_due_at: '2026-12-28T10:00:00Z',
    created_at: '2026-12-25T07:00:00Z',
  },
]

const SAMPLE_DETAIL = {
  grievance_id: 'g-q-101',
  department_id: 'WATER_SUPPLY',
  policy_department_name: 'Water Supply Dept',
  status: 'ASSIGNED',
  priority: 'HIGH',
  resolution_summary: null,
  resolution_actor: null,
  history: [
    {
      history_id: 'h-1',
      from_status: 'SUBMITTED',
      to_status: 'ASSIGNED',
      actor_type: 'SYSTEM',
      citizen_summary: 'Assigned to Water Supply Dept',
      outcome_summary: null,
      created_at: '2026-12-25T08:05:00Z',
    },
  ],
}

describe('Phase 4.15.3 Officer Experience', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('renders Grievance Queue, supports search/status filtering, and handles error + retry', async () => {
    let failQueue = true
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      if (url.includes('/api/v1/sla/alerts')) {
        return jsonResponse({ items: [], total: 0, skipped_invalid_records: 0 })
      }
      if (url.includes('/grievances?status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0 })
      }
      if (url.includes('/api/v1/officer/grievances?')) {
        if (failQueue) {
          return jsonResponse({ detail: 'Queue service unavailable' }, 503)
        }
        return jsonResponse({ items: SAMPLE_QUEUE, total: SAMPLE_QUEUE.length })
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

    fireEvent.click(screen.getByRole('button', { name: /Grievance Queue/i }))
    await screen.findByText(/Unable to load grievance queue/i)

    failQueue = false
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await screen.findByText('g-q-101')
    expect(screen.getByText('g-q-102')).toBeInTheDocument()

    // Search filters down to matching row
    fireEvent.change(
      screen.getByPlaceholderText(/Filter by Grievance ID, category, department, or priority/i),
      { target: { value: 'Road Repair' } },
    )
    expect(screen.queryByText('g-q-101')).not.toBeInTheDocument()
    expect(screen.getByText('g-q-102')).toBeInTheDocument()
  })

  it('allows OFFICER to open detail, validate & transition status to RESOLVED with confirmation modal', async () => {
    let transitionCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const method = (init?.method ?? 'GET').toUpperCase()

      if (url.includes('/api/v1/sla/alerts')) {
        return jsonResponse({ items: [], total: 0, skipped_invalid_records: 0 })
      }
      if (url.includes('/grievances?status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0 })
      }
      if (url.includes('/api/v1/officer/grievances?')) {
        return jsonResponse({ items: SAMPLE_QUEUE, total: SAMPLE_QUEUE.length })
      }
      if (url.endsWith('/api/v1/officer/grievances/g-q-101') && method === 'GET') {
        return jsonResponse(SAMPLE_DETAIL)
      }
      if (url.endsWith('/api/v1/officer/grievances/g-q-101/transition') && method === 'POST') {
        transitionCalls += 1
        return jsonResponse({
          ...SAMPLE_DETAIL,
          status: 'RESOLVED',
          resolution_summary: 'Pipeline valve replaced and tested.',
          history: [
            ...SAMPLE_DETAIL.history,
            {
              history_id: 'h-2',
              from_status: 'ASSIGNED',
              to_status: 'RESOLVED',
              actor_type: 'OFFICER',
              citizen_summary: 'Pipeline valve replaced and tested.',
              outcome_summary: 'Pipeline valve replaced and tested.',
              created_at: '2026-12-25T11:00:00Z',
            },
          ],
        })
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

    fireEvent.click(screen.getByRole('button', { name: /Grievance Queue/i }))
    await screen.findByText('g-q-101')
    fireEvent.click(screen.getAllByRole('button', { name: 'Open Details' })[0])

    await screen.findByText(/Grievance History & Resolution/i)
    expect(screen.getByText('Assigned to Water Supply Dept')).toBeInTheDocument()

    // Attempt RESOLVED without summary -> validation error
    fireEvent.change(screen.getByLabelText(/Target status/i), { target: { value: 'RESOLVED' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit Status Update' }))
    await screen.findByText(/Resolution summary must be at least 5 characters/i)
    expect(transitionCalls).toBe(0)

    // Provide valid summary and confirm modal
    fireEvent.change(screen.getByLabelText(/Resolution summary/i), {
      target: { value: 'Pipeline valve replaced and tested.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Submit Status Update' }))
    await screen.findByRole('dialog')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm RESOLVED' }))

    await waitFor(() => expect(transitionCalls).toBe(1))
    await screen.findByText(/Status updated to RESOLVED/i)
  })

  it('allows ADMIN to assign/reassign an officer with validation and confirmation modal', async () => {
    let assignCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const method = (init?.method ?? 'GET').toUpperCase()

      if (url.includes('/api/v1/sla/alerts')) {
        return jsonResponse({ items: [], total: 0, skipped_invalid_records: 0 })
      }
      if (url.includes('/grievances?status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0 })
      }
      if (url.includes('/api/v1/admin/grievances?')) {
        return jsonResponse({ items: SAMPLE_QUEUE, total: SAMPLE_QUEUE.length })
      }
      if (url.endsWith('/api/v1/admin/grievances/g-q-101') && method === 'GET') {
        return jsonResponse(SAMPLE_DETAIL)
      }
      if (url.endsWith('/api/v1/admin/grievances/g-q-101/assign') && method === 'POST') {
        assignCalls += 1
        return jsonResponse({
          ...SAMPLE_DETAIL,
          status: 'ASSIGNED',
        })
      }
      return jsonResponse({}, 404)
    })

    render(
      <OperationsWorkspace
        token="tok-adm"
        userEmail="admin@nanded.demo.invalid"
        role="ADMIN"
        onSignOut={() => undefined}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: /Grievance Queue/i }))
    await screen.findByText('g-q-101')
    fireEvent.click(screen.getAllByRole('button', { name: 'Open Details' })[0])

    await screen.findByText(/Assign \/ Reassign Officer/i)
    fireEvent.change(screen.getByLabelText(/Officer User ID/i), {
      target: { value: 'officer-nanded-02' },
    })
    fireEvent.change(screen.getByLabelText(/Assignment Reason/i), {
      target: { value: 'Balancing ward field inspection load.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Assign Officer' }))
    await screen.findByRole('dialog')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Assignment' }))

    await waitFor(() => expect(assignCalls).toBe(1))
    await screen.findByText(/Grievance assigned/i)
  })

  it('integrates AI Investigation & Workflow workspaces inside OfficerGrievanceDetailPanel with return to details', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const method = (init?.method ?? 'GET').toUpperCase()

      if (url.includes('/api/v1/sla/alerts')) {
        return jsonResponse({ items: [], total: 0, skipped_invalid_records: 0 })
      }
      if (url.includes('/grievances?status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0 })
      }
      if (url.includes('/api/v1/officer/grievances?')) {
        return jsonResponse({ items: SAMPLE_QUEUE, total: SAMPLE_QUEUE.length })
      }
      if (url.endsWith('/api/v1/officer/grievances/g-q-101') && method === 'GET') {
        return jsonResponse(SAMPLE_DETAIL)
      }
      if (url.endsWith('/api/v1/grievances/g-q-101/recommendations') && method === 'GET') {
        return jsonResponse({
          total: 1,
          items: [
            {
              recommendation_id: 'rec-101',
              grievance_id: 'g-q-101',
              requested_by_user_id: 'u-off-01',
              status: 'PENDING_REVIEW',
              advisory_only: true,
              retrieval_mode: 'HYBRID_PGVECTOR',
              insufficient_evidence: false,
              conflicting_evidence: false,
              invalid_citations_rejected: 0,
              confidence: 0.84,
              recommended_next_action: 'Inspect Ward 4 distribution valve per SOP WATER-01.',
              explanation: 'Water pressure loss matches SOP WATER-01 valve inspection trigger.',
              uncertainty_note: 'Field pressure reading not yet recorded.',
              ai_provider: 'mock',
              ai_model_name: 'mock-triage-v1',
              prompt_id: 'rec_v1',
              prompt_version: '1.0',
              sop_references: ['WATER-01'],
              cited_chunk_ids: ['chk-1'],
              supporting_evidence: ['SOP WATER-01: Inspect district distribution valve within 24h.'],
              retrieved_evidence: [
                {
                  chunk_id: 'chk-1',
                  document_id: 'doc-1',
                  source_key: 'water-sop',
                  title: 'Water Supply Complaint SOP',
                  version: 1,
                  status: 'ACTIVE',
                  department_id: 'WATER_SUPPLY',
                  category_id: 'WATER',
                  source_origin: 'SYNTHETIC_DEMO',
                  is_synthetic: true,
                  access_scope: 'PUBLIC',
                  excerpt: 'Inspect district distribution valve within 24h.',
                  score: 0.91,
                  retrieval_source: 'HYBRID_RRF',
                },
              ],
              evidence_gaps: {
                missing_information: ['Field pressure gauge reading'],
                missing_documents: [],
                unverified_claims: [],
                contradictory_notes: [],
                officer_questions: ['Has the ward valve been checked?'],
              },
              facts: ['Grievance assigned to Water Supply Dept'],
              claims: ['Low water pressure reported in Ward 4'],
              assumptions: ['Pressure drop may indicate valve blockage'],
              risks_and_limitations: ['Advisory only; requires field verification'],
              alternative_actions: [],
              reviewed_by_user_id: null,
              review_comment: null,
              reviewed_at: null,
              created_at: '2026-12-25T09:00:00Z',
              updated_at: '2026-12-25T09:00:00Z',
            },
          ],
        })
      }
      if (url.endsWith('/api/v1/grievances/g-q-101/workflows') && method === 'GET') {
        return jsonResponse([])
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

    fireEvent.click(screen.getByRole('button', { name: /Grievance Queue/i }))
    await screen.findByText('g-q-101')
    fireEvent.click(screen.getAllByRole('button', { name: 'Open Details' })[0])

    await screen.findByText(/Confirmed Backend Grievance Record/i)
    expect(screen.getByText(/Workflow State & Oversight/i)).toBeInTheDocument()

    // Switch to AI Investigation workspace
    fireEvent.click(screen.getByRole('tab', { name: /AI Investigation & Recommendations/i }))
    await screen.findByText(/Advisory AI Investigation/i)
    await screen.findByText(/Inspect Ward 4 distribution valve per SOP WATER-01/i)
    expect(screen.getByText(/Field pressure gauge reading/i)).toBeInTheDocument()

    // Return to Grievance Details
    fireEvent.click(screen.getByRole('button', { name: 'Return to Grievance Details' }))
    await screen.findByText(/Confirmed Backend Grievance Record/i)

    // Switch to Workflow workspace and return
    fireEvent.click(screen.getByRole('tab', { name: 'Workflow' }))
    await screen.findByText(/Human review gates apply before consequential actions/i)
    fireEvent.click(screen.getByRole('button', { name: 'Return to Grievance Details' }))
    await screen.findByText(/Confirmed Backend Grievance Record/i)
  })
})

describe('Phase 4.16 OfficerPortal Complete Workspace', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('renders empty state when no grievances are assigned', async () => {
    const { OfficerPortal } = await import('./OfficerPortal.tsx')
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/officer/dashboard') {
          return new Response(
            JSON.stringify({
              officer_user_id: 'u-off-1',
              officer_email: 'officer@nanded.demo.invalid',
              department_id: 'D002',
              assigned_total: 0,
              open_count: 0,
              in_progress_count: 0,
              overdue_count: 0,
              due_within_24h_count: 0,
              due_1_to_3_days_count: 0,
              later_count: 0,
              resolved_count: 0,
              disputed_count: 0,
              priority_distribution: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 },
              capacity_status: 'Not configured',
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url === '/api/v1/officer/pins') {
          return new Response(JSON.stringify({ grievance_ids: [] }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        }
        return new Response(JSON.stringify({ items: [], total: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }),
    )

    render(
      <OfficerPortal
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        onSignOut={vi.fn()}
      />,
    )

    expect(await screen.findByText(/You're all caught up\./i)).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button', { name: /All cases/i })[0])
    expect(await screen.findByText(/No grievances are currently assigned to you\./i)).toBeInTheDocument()
  })

  it('normalizes backend status_history payload and renders timeline without crashing', async () => {
    const { OfficerPortal } = await import('./OfficerPortal.tsx')
    const gid = 'd2e8669d-781c-492f-aead-a354413b4ec4'
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
        if (url === '/api/v1/officer/dashboard') {
          return jsonResponse({
            officer_user_id: 'off-1',
            officer_email: 'officer@nanded.demo.invalid',
            department_id: 'D002',
            assigned_total: 1,
            open_count: 1,
            in_progress_count: 0,
            overdue_count: 0,
            due_within_24h_count: 0,
            due_1_to_3_days_count: 1,
            later_count: 0,
            resolved_count: 0,
            disputed_count: 0,
            priority_distribution: { CRITICAL: 0, HIGH: 1, MEDIUM: 0, LOW: 0 },
            capacity_status: 'Normal',
          })
        }
        if (url === '/api/v1/officer/pins') {
          return jsonResponse({ grievance_ids: [] })
        }
        if (url.startsWith('/api/v1/officer/grievances?')) {
          return jsonResponse({
            items: [
              {
                grievance_id: gid,
                policy_category: 'Water Supply',
                department_id: 'D002',
                status: 'ASSIGNED',
                priority: 'HIGH',
                sla_due_at: '2026-12-31T10:00:00Z',
                created_at: '2026-12-29T06:12:00Z',
              },
            ],
            total: 1,
          })
        }
        if (url === `/api/v1/officer/grievances/${gid}`) {
          // Realistic backend OfficerGrievanceDetailResponse: uses status_history, NOT history
          return jsonResponse({
            grievance_id: gid,
            category_id: 'C003',
            department_id: 'D002',
            policy_category: 'Water Supply',
            policy_subcategory: 'Pipeline leakage',
            policy_department_name: 'Water Supply Department',
            status: 'ASSIGNED',
            priority: 'HIGH',
            resolution_summary: null,
            resolution_actor: null,
            status_history: [
              {
                history_id: 'h-backend-1',
                from_status: 'SUBMITTED',
                to_status: 'ASSIGNED',
                actor_type: 'AI_SYSTEM',
                actor_user_id: null,
                citizen_summary: 'Grievance automatically routed and assigned to an authorized department officer.',
                internal_note: 'AI_SYSTEM assigned D002 duty officer.',
                outcome_summary: null,
                outcome_actor: null,
                outcome_at: null,
                created_at: '2026-12-29T06:12:10Z',
              },
            ],
          })
        }
        if (url.includes('/acknowledge') || url.includes('/notes') || url.includes('/evidence')) {
          return jsonResponse(url.includes('/acknowledge') ? null : { items: [] })
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    render(
      <OfficerPortal
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        onSignOut={vi.fn()}
      />,
    )

    const openBtns = await screen.findAllByRole('button', { name: /Open case/i })
    fireEvent.click(openBtns[0])

    expect(
      await screen.findByText(/Grievance automatically routed and assigned to an authorized department officer\./i),
    ).toBeInTheDocument()
    expect(screen.getByText(/Chronological History \(1\)/i)).toBeInTheDocument()
    expect(screen.getByText(/SUBMITTED → ASSIGNED/i)).toBeInTheDocument()
  })

  it('handles missing or null status_history gracefully without crashing', async () => {
    const { OfficerPortal } = await import('./OfficerPortal.tsx')
    const gid = 'd2e8669d-781c-492f-aead-a354413b4ec5'
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
        if (url === '/api/v1/officer/dashboard') {
          return jsonResponse({
            officer_user_id: 'off-1',
            officer_email: 'officer@nanded.demo.invalid',
            department_id: 'D002',
            assigned_total: 1,
            open_count: 1,
            in_progress_count: 0,
            overdue_count: 0,
            due_within_24h_count: 0,
            due_1_to_3_days_count: 1,
            later_count: 0,
            resolved_count: 0,
            disputed_count: 0,
            priority_distribution: { CRITICAL: 0, HIGH: 1, MEDIUM: 0, LOW: 0 },
            capacity_status: 'Normal',
          })
        }
        if (url === '/api/v1/officer/pins') {
          return jsonResponse({ grievance_ids: [] })
        }
        if (url.startsWith('/api/v1/officer/grievances?')) {
          return jsonResponse({
            items: [
              {
                grievance_id: gid,
                policy_category: 'Water Supply',
                department_id: 'D002',
                status: 'ASSIGNED',
                priority: 'HIGH',
                sla_due_at: '2026-12-31T10:00:00Z',
                created_at: '2026-12-29T06:12:00Z',
              },
            ],
            total: 1,
          })
        }
        if (url === `/api/v1/officer/grievances/${gid}`) {
          return jsonResponse({
            grievance_id: gid,
            category_id: 'C003',
            department_id: 'D002',
            policy_category: 'Water Supply',
            policy_subcategory: 'Pipeline leakage',
            policy_department_name: 'Water Supply Department',
            status: 'ASSIGNED',
            priority: 'HIGH',
            resolution_summary: null,
            resolution_actor: null,
            status_history: null,
          })
        }
        if (url.includes('/acknowledge') || url.includes('/notes') || url.includes('/evidence')) {
          return jsonResponse(url.includes('/acknowledge') ? null : { items: [] })
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    render(
      <OfficerPortal
        token="tok-off"
        userEmail="officer@nanded.demo.invalid"
        onSignOut={vi.fn()}
      />,
    )

    const openBtns = await screen.findAllByRole('button', { name: /Open case/i })
    fireEvent.click(openBtns[0])

    expect(await screen.findByText(/No status history recorded\./i)).toBeInTheDocument()
    expect(screen.getByText(/Chronological History \(0\)/i)).toBeInTheDocument()
  })
})
