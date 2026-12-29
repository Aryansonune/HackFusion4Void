import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AdminPortal } from './AdminPortal.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Phase 2 Unified AdminPortal (Governance + Operations & AI)', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('retains governance sections, integrates Operations & AI in ADMIN mode, and preserves sign-out', async () => {
    const onSignOut = vi.fn()
    const calls: string[] = []

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString()
        const method = init?.method ?? 'GET'
        calls.push(`${method} ${url}`)

        if (url.startsWith('/api/v1/departments')) {
          return jsonResponse({
            items: [{ department_id: 'D001', department_name: 'Water Supply' }],
            total: 1,
          })
        }
        if (url === '/api/v1/admin/grievances?limit=100') {
          return jsonResponse({
            items: [
              {
                grievance_id: 'g-adm-1',
                title: 'Main pipe burst',
                status: 'DISPUTED',
                department_id: 'D001',
              },
            ],
            total: 1,
          })
        }
        if (url === '/api/v1/admin/users?limit=100' && method === 'GET') {
          return jsonResponse({
            items: [
              {
                user_id: 'u-off-1',
                email: 'officer@nanded.demo.invalid',
                full_name: 'Water Officer',
                role: 'OFFICER',
                department_id: 'D001',
                is_active: true,
              },
            ],
            total: 1,
          })
        }
        if (url === '/api/v1/sla/alerts') {
          return jsonResponse({ items: [], total: 0, skipped_invalid: 0 })
        }
        if (url.startsWith('/api/v1/admin/grievances?limit=50')) {
          return jsonResponse({
            items: [
              {
                grievance_id: 'g-adm-1',
                category_id: 'C001',
                department_id: 'D001',
                status: 'DISPUTED',
                priority: 'HIGH',
                title: 'Main pipe burst',
                policy_sensitive: false,
                policy_identity_hiding: false,
                sla_due_at: '2026-12-30T00:00:00Z',
                created_at: '2026-12-25T00:00:00Z',
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
          })
        }
        if (url === '/api/v1/admin/grievances?status=DISPUTED') {
          return jsonResponse({
            items: [
              {
                grievance_id: 'g-adm-1',
                category_id: 'C001',
                department_id: 'D001',
                status: 'DISPUTED',
                priority: 'HIGH',
                title: 'Main pipe burst',
                policy_sensitive: false,
                policy_identity_hiding: false,
                sla_due_at: '2026-12-30T00:00:00Z',
                created_at: '2026-12-25T00:00:00Z',
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
          })
        }
        return jsonResponse({ items: [], total: 0 })
      }),
    )

    render(
      <AdminPortal
        token="tok-admin"
        userEmail="admin@nanded.demo.invalid"
        onSignOut={onSignOut}
      />,
    )

    // 1. Overview governance section loads (Features 1–6)
    expect(await screen.findByText(/Total Grievances/i)).toBeInTheDocument()

    // 2. Officer & User Management section works (Features 7–12)
    fireEvent.click(screen.getByRole('button', { name: /Officers & Users/i }))
    expect(await screen.findByText('officer@nanded.demo.invalid')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /\+ New Officer/i }))
    expect(screen.getByRole('button', { name: /Save OFFICER Account/i })).toBeInTheDocument()

    // 3. Grievance Operations section works (Features 13–18)
    fireEvent.click(screen.getByRole('button', { name: /Grievances/i }))
    expect(await screen.findByRole('button', { name: 'Export CSV' })).toBeInTheDocument()

    // 4. Switch to Operations & AI -> renders OperationsWorkspace in ADMIN mode
    const beforeOpsCalls = calls.length
    fireEvent.click(screen.getByRole('button', { name: /Operations Console/i }))
    expect(await screen.findByRole('button', { name: /Disputed Cases \(1\)/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Grievance Queue \(1\)/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /AI Evaluation & Observability/i })).toBeInTheDocument()

    // AdminPortal should NOT fire a redundant ?limit=100 call when entering Operations & AI
    const newCalls = calls.slice(beforeOpsCalls)
    expect(newCalls.some((c) => c.includes('/api/v1/admin/grievances?limit=100'))).toBe(false)

    // 5. Disputed Cases tab exposes Admin Adjudication actions
    fireEvent.click(screen.getByRole('button', { name: /Disputed Cases \(1\)/i }))
    expect(await screen.findByRole('button', { name: 'Reopen' })).toBeInTheDocument()

    // 6. Switching back to Overview keeps session intact
    fireEvent.click(screen.getByRole('button', { name: 'Overview' }))
    expect(await screen.findByText(/Total Grievances/i)).toBeInTheDocument()
    expect(onSignOut).not.toHaveBeenCalled()

    // 7. Sign Out uses App.tsx handler
    fireEvent.click(screen.getByRole('button', { name: 'Sign Out' }))
    expect(onSignOut).toHaveBeenCalledTimes(1)
  }, 15000)
})
