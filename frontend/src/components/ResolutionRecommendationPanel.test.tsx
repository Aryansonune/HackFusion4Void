import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App.tsx'
import type { ResolutionRecommendation } from '../types/operations.ts'
import { OperationsWorkspace } from './OperationsWorkspace.tsx'
import { ResolutionRecommendationPanel } from './ResolutionRecommendationPanel.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeRec(
  overrides: Partial<ResolutionRecommendation> = {},
): ResolutionRecommendation {
  return {
    recommendation_id: 'rec-001',
    grievance_id: 'g-water-001',
    requested_by_user_id: 'u-off-1',
    status: 'PENDING_REVIEW',
    advisory_only: true,
    retrieval_mode: 'KEYWORD_ONLY_PGVECTOR_UNAVAILABLE',
    insufficient_evidence: false,
    conflicting_evidence: false,
    invalid_citations_rejected: 0,
    confidence: 0.82,
    recommended_next_action:
      'Schedule field valve inspection and verify pipeline pressure logs.',
    explanation:
      'Water supply SOP specifies pressure verification within 5 days.',
    uncertainty_note:
      'Advisory only; officer must verify field logs before closing.',
    ai_provider: 'gemini',
    ai_model_name: 'gemini-2.5-flash',
    prompt_id: 'recommendation.grounded_resolution',
    prompt_version: 'v1',
    sop_references: ['synthetic-water-supply-sop v1'],
    retrieved_evidence: [
      {
        chunk_id: 'chunk-water-01',
        document_id: 'doc-water-01',
        source_key: 'synthetic-water-supply-sop',
        title: 'Water Supply Complaint SOP',
        version: 1,
        status: 'ACTIVE',
        department_id: 'D002',
        category_id: 'C004',
        source_origin: 'SYNTHETIC_DEMO',
        is_synthetic: true,
        access_scope: 'OFFICER_DEPARTMENT',
        excerpt:
          'SYNTHETIC DEMO POLICY. Inspect main valve within 5 days and log pressure.',
        score: 0.88,
        retrieval_source: 'KEYWORD_FTS',
      },
    ],
    cited_chunk_ids: ['chunk-water-01'],
    supporting_evidence: ['Main valve inspection procedure in Water SOP.'],
    evidence_gaps: {
      missing_information: ['Latest pressure reading from Ward 4.'],
      missing_documents: ['Field inspection photo'],
      unverified_claims: ['Outage duration of 72 hours.'],
      contradictory_notes: ['Prior log marked normal pressure.'],
      officer_questions: ['Has valve operator inspected Ward 4?'],
    },
    facts: ['Grievance is ASSIGNED to D002.'],
    claims: ['Citizen reports 3-day water disruption.'],
    assumptions: ['No main trunk rupture confirmed yet.'],
    risks_and_limitations: ['Synthetic demo SOP only.'],
    alternative_actions: [
      {
        action: 'Dispatch temporary water tanker',
        when_appropriate: 'If outage exceeds 48 hours.',
        trade_off: 'Short-term operational cost.',
      },
    ],
    reviewed_by_user_id: null,
    review_comment: null,
    reviewed_at: null,
    created_at: '2026-12-25T01:00:00Z',
    updated_at: '2026-12-25T01:00:00Z',
    ...overrides,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Phase 4.10 Officer/Admin Resolution Recommendation Review Panel', () => {
  it('1 & 2 & 3. Authorized officer opens Review AI from OperationsWorkspace and inspects overview, separated assessment, and expandable citations', async () => {
    const rec = makeRec({ invalid_citations_rejected: 1 })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/sla/alerts') {
        return jsonResponse({
          items: [
            {
              grievance_id: 'g-water-001',
              title: 'Irregular drinking water supply',
              category_id: 'C004',
              department_id: 'D002',
              status: 'ASSIGNED',
              priority: 'HIGH',
              broad_location_taluka: 'Nanded',
              policy_sensitive: false,
              policy_identity_hiding: false,
              created_at: '2026-12-20T00:00:00Z',
              sla_due_at: '2026-12-25T00:00:00Z',
              elapsed_hours: 48,
              remaining_hours: 72,
              utilization_ratio: 0.4,
              risk_level: 'AT_RISK',
              recommended_action: 'Monitor SLA',
              has_active_escalation: false,
            },
          ],
          total: 1,
          skipped_invalid_records: 0,
          risk_counts: { AT_RISK: 1 },
        })
      }
      if (url.includes('/officer/grievances?status=DISPUTED')) {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 })
      }
      if (url === '/api/v1/grievances/g-water-001/recommendations') {
        return jsonResponse({ items: [rec], total: 1 })
      }
      return jsonResponse({ detail: `Unhandled ${url}` }, 404)
    })

    render(
      <OperationsWorkspace
        token="off-tok"
        userEmail="officer.water@nanded.demo.invalid"
        role="OFFICER"
        onSignOut={() => {}}
      />,
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Review AI' }))

    // Overview & Advisory Notice
    expect(
      await screen.findByText('Resolution Recommendation Review'),
    ).toBeInTheDocument()
    expect(screen.getByText('rec-001')).toBeInTheDocument()
    expect(screen.getByText('82%')).toBeInTheDocument()
    expect(
      screen.getByText(/Keyword FTS Only \(pgvector unavailable\)/),
    ).toBeInTheDocument()
    expect(screen.getByText('ADVISORY ONLY')).toBeInTheDocument()

    // Separated Investigation Assessment sections
    expect(screen.getByText('Verified Context Facts')).toBeInTheDocument()
    expect(screen.getByText('Grievance is ASSIGNED to D002.')).toBeInTheDocument()
    expect(
      screen.getByText('Citizen-Reported Claims (Unverified)'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Citizen reports 3-day water disruption.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Assumptions & Unverified Info'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('No main trunk rupture confirmed yet.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Prior log marked normal pressure.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Has valve operator inspected Ward 4?'),
    ).toBeInTheDocument()

    // Citation guardrail warning + expandable excerpt
    expect(
      screen.getByText(/1 unretrieved or fabricated citation\(s\) were rejected/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Inspect main valve within 5 days/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inspect Excerpt' }))
    expect(
      screen.getByText(/Inspect main valve within 5 days/),
    ).toBeInTheDocument()
  })

  it('4 & 9. Approve action calls backend API and refreshes recommendation with reviewer metadata', async () => {
    let reviewCalls = 0
    let getCalls = 0
    const pendingRec = makeRec({ status: 'PENDING_REVIEW' })
    const approvedRec = makeRec({
      status: 'APPROVED',
      reviewed_by_user_id: 'u-off-1',
      review_comment: 'Verified with field team.',
      reviewed_at: '2026-12-25T01:30:00Z',
    })

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/grievances/g-water-001/recommendations') {
        getCalls += 1
        return jsonResponse({
          items: [reviewCalls > 0 ? approvedRec : pendingRec],
          total: 1,
        })
      }
      if (
        url === '/api/v1/recommendations/rec-001/review' &&
        init?.method === 'POST'
      ) {
        reviewCalls += 1
        const body = JSON.parse(String(init.body))
        expect(body.decision).toBe('APPROVED')
        expect(body.review_comment).toBe('Verified with field team.')
        return jsonResponse(approvedRec)
      }
      return jsonResponse({ detail: `Unhandled ${url}` }, 404)
    })

    render(
      <ResolutionRecommendationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001', department_id: 'D002' }}
      />,
    )

    fireEvent.click(
      await screen.findByRole('button', { name: 'Approve Recommendation' }),
    )
    fireEvent.change(screen.getByLabelText(/Review Comment/), {
      target: { value: 'Verified with field team.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm APPROVED' }))

    expect(
      await screen.findByText(/Recommendation marked APPROVED/),
    ).toBeInTheDocument()
    expect(reviewCalls).toBe(1)
    expect(getCalls).toBe(2)
    expect(screen.getByText('Verified with field team.')).toBeInTheDocument()
    expect(screen.getByText('Approved (Advisory)')).toBeInTheDocument()
  })

  it('5 & 6. Reject and Request Revision both require a non-empty review comment', async () => {
    let reviewCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/grievances/g-water-001/recommendations') {
        return jsonResponse({ items: [makeRec()], total: 1 })
      }
      if (
        url === '/api/v1/recommendations/rec-001/review' &&
        init?.method === 'POST'
      ) {
        reviewCalls += 1
        return jsonResponse(makeRec({ status: 'REJECTED' }))
      }
      return jsonResponse({}, 404)
    })

    render(
      <ResolutionRecommendationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001' }}
      />,
    )

    // Reject without comment
    fireEvent.click(
      await screen.findByRole('button', { name: 'Reject Recommendation' }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Confirm REJECTED' }))
    expect(
      screen.getByText(
        'A review comment is required when rejecting or requesting revision.',
      ),
    ).toBeInTheDocument()
    expect(reviewCalls).toBe(0)

    // Cancel and try Request Revision without comment
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    fireEvent.click(screen.getByRole('button', { name: 'Request Revision' }))
    fireEvent.click(
      screen.getByRole('button', { name: 'Confirm NEEDS_REVISION' }),
    )
    expect(
      screen.getByText(
        'A review comment is required when rejecting or requesting revision.',
      ),
    ).toBeInTheDocument()
    expect(reviewCalls).toBe(0)
  })

  it('7. Disables invalid state review actions when recommendation is APPROVED and allows resubmit when NEEDS_REVISION', async () => {
    let submitCalls = 0
    const needsRev = makeRec({
      status: 'NEEDS_REVISION',
      reviewed_by_user_id: 'u-admin-1',
      review_comment: 'Add pressure log.',
      reviewed_at: '2026-12-25T01:15:00Z',
    })
    const resubmitted = makeRec({ status: 'PENDING_REVIEW' })

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/grievances/g-water-001/recommendations') {
        return jsonResponse({
          items: [submitCalls > 0 ? resubmitted : needsRev],
          total: 1,
        })
      }
      if (
        url === '/api/v1/recommendations/rec-001/submit' &&
        init?.method === 'POST'
      ) {
        submitCalls += 1
        return jsonResponse(resubmitted)
      }
      return jsonResponse({}, 404)
    })

    render(
      <ResolutionRecommendationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001' }}
      />,
    )

    const approveBtn = await screen.findByRole('button', {
      name: 'Approve Recommendation',
    })
    const revBtn = screen.getByRole('button', { name: 'Request Revision' })
    const rejBtn = screen.getByRole('button', { name: 'Reject Recommendation' })
    expect(approveBtn).toBeDisabled()
    expect(revBtn).toBeDisabled()
    expect(rejBtn).toBeDisabled()

    // NEEDS_REVISION allows Submit for Review
    fireEvent.click(screen.getByRole('button', { name: 'Submit for Review' }))
    expect(
      await screen.findByText(/submitted for review \(PENDING_REVIEW\)/),
    ).toBeInTheDocument()
    expect(submitCalls).toBe(1)
  })

  it('8 & 11. Handles loading, empty recommendation list, and API error states', async () => {
    let failNext = true
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      if (failNext) {
        failNext = false
        return jsonResponse(
          { detail: 'Cross-department access denied.' },
          403,
        )
      }
      return jsonResponse({ items: [], total: 0 })
    })

    render(
      <ResolutionRecommendationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001' }}
      />,
    )

    expect(
      await screen.findByText(
        'Unauthorized: Cross-department access denied.',
      ),
    ).toBeInTheDocument()

    // Retry yields empty list
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(
      await screen.findByText('No Resolution Recommendations Yet'),
    ).toBeInTheDocument()
  })

  it('10. Citizen user cannot access officer OperationsWorkspace or recommendation review', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/auth/login') {
        return jsonResponse({
          access_token: 'cit-tok',
          token_type: 'bearer',
          expires_in_seconds: 1800,
          user: {
            user_id: 'u-cit-1',
            email: 'cit@nanded.demo.invalid',
            full_name: 'Citizen',
            role: 'CITIZEN',
            department_id: null,
          },
        })
      }
      if (url === '/api/v1/categories') {
        return jsonResponse([])
      }
      return jsonResponse({}, 404)
    })

    window.history.replaceState(null, '', '/login')
    render(<App />)
    fireEvent.change(screen.getByLabelText(/Email/i), {
      target: { value: 'cit@nanded.demo.invalid' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'CitizenPass!123' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Sign In/i }))

    expect(
      await screen.findByText(/Citizen Grievance Portal/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Resolution Recommendation Review'),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Review AI' }),
    ).not.toBeInTheDocument()
  })

  it('12. Displays AI/provider unavailable fallback and missing-evidence state without fabricated citations', async () => {
    const fallbackRec = makeRec({
      ai_provider: null,
      ai_model_name: null,
      insufficient_evidence: true,
      confidence: 0.0,
      recommended_next_action:
        'NEEDS_REVIEW: AI synthesis is temporarily unavailable; retrieved evidence is preserved below.',
      retrieved_evidence: [],
      cited_chunk_ids: [],
      sop_references: [],
      supporting_evidence: [],
      facts: [],
      claims: [],
      assumptions: [],
    })

    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      jsonResponse({ items: [fallbackRec], total: 1 }),
    )

    render(
      <ResolutionRecommendationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001' }}
      />,
    )

    expect(
      await screen.findByText(/AI Provider Unavailable \/ Fallback Active:/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/No Policy Evidence Retrieved:/),
    ).toBeInTheDocument()
    expect(screen.getByText('No verified facts extracted.')).toBeInTheDocument()
    expect(
      screen.getByText('No citizen-reported claims listed.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('No unverified assumptions recorded.'),
    ).toBeInTheDocument()
  })
})
