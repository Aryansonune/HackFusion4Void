import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { OfficerCommunication } from '../types/operations.ts'
import { CitizenCommunicationsSection } from './CitizenCommunicationsSection.tsx'
import { CommunicationPanel } from './CommunicationPanel.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeComm(
  overrides: Partial<OfficerCommunication> = {},
): OfficerCommunication {
  return {
    communication_id: 'comm-001',
    grievance_id: 'g-water-001',
    communication_type: 'STATUS_UPDATE',
    language: 'mr',
    draft_content: 'पाणी पुरवठा विभाग: आपली तक्रार तपासणीसाठी प्रक्रियेत आहे.',
    final_content: null,
    verified_facts: ['Current Status: ASSIGNED', 'Department: Water Supply Department (D002)'],
    source_context: { status: 'ASSIGNED' },
    ai_provider: 'mock',
    ai_model_name: 'gemini-2.5-flash',
    prompt_id: 'communication.citizen_update',
    prompt_version: 'v1',
    fallback_used: false,
    status: 'DRAFT',
    delivery_status: 'NOT_SENT',
    delivery_provider: null,
    delivery_reference_id: null,
    delivery_error_sanitized: null,
    created_by_user_id: 'u-off-1',
    reviewed_by_user_id: null,
    review_comment: null,
    approved_at: null,
    queued_at: null,
    delivered_at: null,
    created_at: '2026-12-25T02:00:00Z',
    updated_at: '2026-12-25T02:00:00Z',
    ...overrides,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Phase 4.11 Citizen Communication Intelligence UI', () => {
  it('supports language selection, draft generation, editing, submission, approval, and mock send', async () => {
    let stage: 'empty' | 'draft' | 'edited' | 'pending' | 'approved' | 'sent' = 'empty'

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url === '/api/v1/grievances/g-water-001/communications' && (!init?.method || init.method === 'GET')) {
        if (stage === 'empty') return jsonResponse({ items: [], total: 0 })
        if (stage === 'draft') return jsonResponse({ items: [makeComm()], total: 1 })
        if (stage === 'edited') {
          return jsonResponse({
            items: [makeComm({ draft_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.' })],
            total: 1,
          })
        }
        if (stage === 'pending') {
          return jsonResponse({
            items: [
              makeComm({
                status: 'PENDING_REVIEW',
                draft_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.',
              }),
            ],
            total: 1,
          })
        }
        if (stage === 'approved') {
          return jsonResponse({
            items: [
              makeComm({
                status: 'APPROVED',
                draft_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.',
                final_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.',
                approved_at: '2026-12-25T02:10:00Z',
              }),
            ],
            total: 1,
          })
        }
        return jsonResponse({
          items: [
            makeComm({
              status: 'SENT',
              delivery_status: 'MOCK_DELIVERED',
              delivery_provider: 'mock',
              delivery_reference_id: 'mock-comm-1234',
              final_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.',
              approved_at: '2026-12-25T02:10:00Z',
              delivered_at: '2026-12-25T02:11:00Z',
            }),
          ],
          total: 1,
        })
      }

      if (url === '/api/v1/grievances/g-water-001/communications' && init?.method === 'POST') {
        const body = JSON.parse(String(init.body))
        expect(body.language).toBe('mr')
        stage = 'draft'
        return jsonResponse(makeComm(), 201)
      }
      if (url === '/api/v1/communications/comm-001' && init?.method === 'PATCH') {
        stage = 'edited'
        return jsonResponse(makeComm({ draft_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.' }))
      }
      if (url === '/api/v1/communications/comm-001/submit' && init?.method === 'POST') {
        stage = 'pending'
        return jsonResponse(makeComm({ status: 'PENDING_REVIEW' }))
      }
      if (url === '/api/v1/communications/comm-001/review' && init?.method === 'POST') {
        stage = 'approved'
        return jsonResponse(makeComm({ status: 'APPROVED', final_content: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.' }))
      }
      if (url === '/api/v1/communications/comm-001/send' && init?.method === 'POST') {
        stage = 'sent'
        return jsonResponse(
          makeComm({
            status: 'SENT',
            delivery_status: 'MOCK_DELIVERED',
            delivery_reference_id: 'mock-comm-1234',
          }),
        )
      }
      return jsonResponse({}, 404)
    })

    render(
      <CommunicationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001', department_id: 'D002', status: 'ASSIGNED' }}
      />,
    )

    expect(await screen.findByText('No Citizen Communications Yet')).toBeInTheDocument()

    // Select Marathi and generate
    fireEvent.change(screen.getByLabelText('Target Language'), { target: { value: 'mr' } })
    fireEvent.click(screen.getByRole('button', { name: 'Generate Citizen Update' }))
    expect(await screen.findByText('Current Status: ASSIGNED')).toBeInTheDocument()

    // Edit and save draft
    fireEvent.change(screen.getByLabelText('Communication Draft Content'), {
      target: { value: 'सुधारित मराठी संदेश: तपासणी सुरू आहे.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Draft' }))
    expect(await screen.findByText('Draft changes saved.')).toBeInTheDocument()

    // Submit & Approve
    fireEvent.click(screen.getByRole('button', { name: 'Submit for Review' }))
    expect(await screen.findByText(/PENDING_REVIEW/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Approve Update' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm APPROVED' }))
    expect(await screen.findByText('Communication marked APPROVED.')).toBeInTheDocument()

    // Send via mock provider
    fireEvent.click(screen.getByRole('button', { name: 'Send Update' }))
    expect(await screen.findByText(/Mock delivery recorded \(ref: mock-comm-1234\)/)).toBeInTheDocument()
  })

  it('requires comment on rejection/revision and handles unauthorized/error states', async () => {
    let failFirst = true
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      if (failFirst) {
        failFirst = false
        return jsonResponse({ detail: 'Cross-department access denied.' }, 403)
      }
      return jsonResponse({ items: [makeComm({ status: 'PENDING_REVIEW' })], total: 1 })
    })

    render(
      <CommunicationPanel
        token="off-tok"
        role="OFFICER"
        caseSummary={{ grievance_id: 'g-water-001' }}
      />,
    )

    expect(await screen.findByText('Unauthorized: Cross-department access denied.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Reject Update' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm REJECTED' }))
    expect(
      screen.getByText('A review comment is required when rejecting or requesting revision.'),
    ).toBeInTheDocument()
  })

  it('renders citizen-facing approved communication history without internal metadata', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/grievances?limit=50') {
        return jsonResponse({
          items: [
            {
              grievance_id: 'g-water-001',
              title: 'Irregular drinking water supply',
              status: 'ASSIGNED',
              policy_department_name: 'Water Supply Department',
              policy_category: 'Water Supply',
              created_at: '2026-12-20T00:00:00Z',
            },
          ],
          total: 1,
        })
      }
      if (url === '/api/v1/citizen/grievances/g-water-001/communications') {
        return jsonResponse({
          grievance_id: 'g-water-001',
          grievance_status: 'ASSIGNED',
          items: [
            {
              communication_id: 'comm-001',
              grievance_id: 'g-water-001',
              communication_type: 'STATUS_UPDATE',
              language: 'hi',
              message_content: 'आपकी शिकायत जल आपूर्ति विभाग द्वारा देखी जा रही है।',
              status: 'SENT',
              delivery_status: 'MOCK_DELIVERED',
              approved_at: '2026-12-25T02:10:00Z',
              delivered_at: '2026-12-25T02:11:00Z',
              created_at: '2026-12-25T02:00:00Z',
            },
          ],
          total: 1,
        })
      }
      return jsonResponse({}, 404)
    })

    render(<CitizenCommunicationsSection token="cit-tok" />)
    expect(await screen.findByText('Official Grievance Updates')).toBeInTheDocument()
    expect(
      screen.getByText('आपकी शिकायत जल आपूर्ति विभाग द्वारा देखी जा रही है।'),
    ).toBeInTheDocument()
    expect(screen.getByText('HI')).toBeInTheDocument()
  })
})
