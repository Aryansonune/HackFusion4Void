import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { WardHotspotAndExceptionsPanel } from './AutonomousRoutingWidgets.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('WardHotspotAndExceptionsPanel defensive radar normalization', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('handles empty {} radar payload without throwing TypeError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/routing/radar') return jsonResponse({})
        if (url.startsWith('/api/v1/routing/exceptions')) return jsonResponse({})
        if (url === '/api/v1/routing/config') return jsonResponse({ auto_assignment_enabled: true })
        return jsonResponse({}, 404)
      }),
    )

    render(
      <WardHotspotAndExceptionsPanel
        token="tok-admin"
        onSelectGrievance={vi.fn()}
        onRefreshParent={vi.fn()}
      />,
    )

    expect(await screen.findByText(/No clusters recorded\./i)).toBeInTheDocument()
    expect(screen.getByText(/No active officers provisioned\./i)).toBeInTheDocument()
  })

  it('handles null hotspots and officer_workloads gracefully', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/routing/radar') {
          return jsonResponse({ hotspots: null, department_bottlenecks: null, officer_workloads: null })
        }
        if (url.startsWith('/api/v1/routing/exceptions')) return jsonResponse({ items: null, total: 0 })
        if (url === '/api/v1/routing/config') return jsonResponse({ auto_assignment_enabled: false })
        return jsonResponse({}, 404)
      }),
    )

    render(
      <WardHotspotAndExceptionsPanel
        token="tok-admin"
        onSelectGrievance={vi.fn()}
        onRefreshParent={vi.fn()}
      />,
    )

    expect(await screen.findByText(/AI Auto-Assign: OFF/i)).toBeInTheDocument()
    expect(screen.getByText(/No clusters recorded\./i)).toBeInTheDocument()
  })

  it('renders hotspots and officer workloads when present', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString()
        if (url === '/api/v1/routing/radar') {
          return jsonResponse({
            hotspots: [
              {
                taluka: 'Nanded',
                locality: 'Ward 4',
                total_count: 3,
                active_count: 2,
                high_critical_count: 1,
                departments: ['Water Supply Department'],
                is_hotspot: true,
              },
            ],
            department_bottlenecks: [],
            officer_workloads: [
              {
                user_id: 'u-1',
                full_name: 'Shrikant Kadam',
                department_id: 'D002',
                department_name: 'Water Supply Department',
                is_available: true,
                can_handle_sensitive: false,
                is_designated_duty_officer: true,
                active_count: 2,
                high_priority_count: 1,
                sla_risk_count: 0,
              },
            ],
          })
        }
        if (url.startsWith('/api/v1/routing/exceptions')) return jsonResponse({ items: [], total: 0 })
        if (url === '/api/v1/routing/config') return jsonResponse({ auto_assignment_enabled: true })
        return jsonResponse({}, 404)
      }),
    )

    render(
      <WardHotspotAndExceptionsPanel
        token="tok-admin"
        onSelectGrievance={vi.fn()}
        onRefreshParent={vi.fn()}
      />,
    )

    expect(await screen.findByText(/Ward 4 \(Nanded\)/i)).toBeInTheDocument()
    expect(screen.getByText('Shrikant Kadam')).toBeInTheDocument()
  })
})
