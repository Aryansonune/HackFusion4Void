import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CitizenTaskProgress } from './CitizenTaskProgress.tsx'

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const PROGRESS = {
  grievance_id: 'g1',
  total_steps: 2,
  completed_steps: 0,
  can_start_now: 1,
  summary: '0 of 2 department steps completed.',
  steps: [
    { step: 1, title: 'Repair burst pipe', department: 'Water Supply Department', status: 'READY', status_text: 'Ready to start', waiting_on_steps: [], expected_by: '2099-01-02T10:00:00+00:00', is_overdue: false },
    { step: 2, title: 'Repair road surface', department: 'Public Works Department', status: 'BLOCKED', status_text: 'Waiting for step 1 to finish', waiting_on_steps: [1], expected_by: '2099-01-03T10:00:00+00:00', is_overdue: false },
  ],
}

describe('CitizenTaskProgress', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('explains what is waiting on what in plain English', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(PROGRESS)))
    render(<CitizenTaskProgress token="t" grievanceId="g1" lang="en" />)
    expect(await screen.findByText('0 of 2 steps completed')).toBeInTheDocument()
    expect(screen.getByText(/Waiting for step 1 to finish/)).toBeInTheDocument()
    expect(screen.getByText(/avoids repeat digging/)).toBeInTheDocument()
  })

  it('shows the same progress in Hindi and Marathi', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(PROGRESS)))
    const { unmount } = render(<CitizenTaskProgress token="t" grievanceId="g1" lang="hi" />)
    expect(await screen.findByText('2 में से 0 चरण पूर्ण')).toBeInTheDocument()
    expect(screen.getByText(/चरण 1 पूरा होने की प्रतीक्षा/)).toBeInTheDocument()
    unmount()
    render(<CitizenTaskProgress token="t" grievanceId="g1" lang="mr" />)
    expect(await screen.findByText('2 पैकी 0 टप्पे पूर्ण')).toBeInTheDocument()
  })

  it('renders nothing when there are no steps or the request fails', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ ...PROGRESS, total_steps: 0, steps: [] })))
    const { container, unmount } = render(<CitizenTaskProgress token="t" grievanceId="g1" lang="en" />)
    await new Promise((r) => setTimeout(r, 20))
    expect(container.firstChild).toBeNull()
    unmount()
    vi.stubGlobal('fetch', vi.fn(async () => json({ detail: 'nope' }, 404)))
    const second = render(<CitizenTaskProgress token="t" grievanceId="g1" lang="en" />)
    await new Promise((r) => setTimeout(r, 20))
    expect(second.container.firstChild).toBeNull()
  })

  it('never shows officer identifiers or hidden details for protected cases', async () => {
    const protectedCase = {
      ...PROGRESS,
      steps: PROGRESS.steps.map((s) => ({ ...s, title: null, department: null })),
    }
    vi.stubGlobal('fetch', vi.fn(async () => json(protectedCase)))
    const { container } = render(<CitizenTaskProgress token="t" grievanceId="g1" lang="en" />)
    await screen.findByText('0 of 2 steps completed')
    expect(container.textContent).not.toMatch(/Water Supply|Public Works|burst pipe/)
  })
})

describe('CitizenTaskProgress malformed responses', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('does not crash on an empty or partial payload', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({})))
    const { container } = render(<CitizenTaskProgress token="t" grievanceId="g1" lang="en" />)
    await new Promise((r) => setTimeout(r, 20))
    expect(container.firstChild).toBeNull()
  })
})
