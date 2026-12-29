import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../api/intakeClient.ts'
import { CitizenGrievanceTracking } from './CitizenGrievanceTracking.tsx'

vi.mock('../../api/intakeClient.ts', () => ({
  ApiClientError: class extends Error { status = 500 },
  fetchMyGrievances: vi.fn(),
  fetchCitizenGrievanceDetail: vi.fn(),
  fetchCitizenGrievanceHistory: vi.fn(),
  fetchCitizenGrievanceCommunications: vi.fn(),
}))

const row = (id: string, title: string, status: string) => ({ grievance_id: id, title, status, policy_category: 'Road', created_at: '2026-01-01T00:00:00Z' })

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  vi.mocked(api.fetchMyGrievances).mockResolvedValue([row('G1', 'Pothole', 'SUBMITTED'), row('G2', 'Leak', 'RESOLVED')] as never)
  vi.mocked(api.fetchCitizenGrievanceDetail).mockImplementation((async (_t: string, id: string) => ({ grievance_id: id, title: id === 'G1' ? 'Pothole' : 'Leak', status: 'SUBMITTED', policy_category: 'Road', policy_department_name: 'PWD', sla_due_at: '2026-01-05T00:00:00Z', complaint_text: 'text', broad_location_taluka: 'T', broad_location_locality: 'L', priority: 'HIGH', resolution_summary: null })) as never)
  vi.mocked(api.fetchCitizenGrievanceHistory).mockResolvedValue({ items: [] } as never)
  vi.mocked(api.fetchCitizenGrievanceCommunications).mockResolvedValue({ items: [] } as never)
})
afterEach(cleanup)

describe('CitizenGrievanceTracking', () => {
  it('lists, searches and opens a case with an empty timeline', async () => {
    render(<CitizenGrievanceTracking token="x" />)
    await screen.findByText('Pothole')
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'leak' } })
    expect(screen.queryByText('Pothole')).toBeNull()
    fireEvent.click(screen.getByText('Leak'))
    expect((await screen.findAllByText('Waiting for backend update.')).length).toBeGreaterThan(0)
  })

  it('offers a follow-up letter when the due date has passed', async () => {
    render(<CitizenGrievanceTracking token="x" initialGrievanceId="G1" />)
    fireEvent.click(await screen.findByText('Draft a follow-up letter'))
    expect((screen.getByLabelText('Draft a follow-up letter') as HTMLTextAreaElement).value).toContain('G1')
  })

  it('shows the empty state with a working report button', async () => {
    vi.mocked(api.fetchMyGrievances).mockResolvedValue([])
    const onReport = vi.fn()
    render(<CitizenGrievanceTracking token="x" onReport={onReport} />)
    await screen.findByText('You have not submitted any complaint yet.')
    fireEvent.click(screen.getAllByText('Report an issue')[0])
    expect(onReport).toHaveBeenCalled()
  })

  it('reports an API failure', async () => {
    vi.mocked(api.fetchMyGrievances).mockRejectedValue(new Error('down'))
    render(<CitizenGrievanceTracking token="x" />)
    expect(await screen.findByText('Could not load your grievances.')).toBeTruthy()
  })
})