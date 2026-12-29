import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  _resetAuthSessionForTests,
  fetchWithAuthRefresh,
  subscribeSessionExpired,
  subscribeSessionUpdate,
} from './authSession.ts'
import { restoreSession } from './intakeClient.ts'

describe('authSession single-flight token refresh', () => {
  beforeEach(() => {
    _resetAuthSessionForTests()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    _resetAuthSessionForTests()
  })

  it('deduplicates concurrent 401s into one refresh call and retries once with new token', async () => {
    const onUpdated = vi.fn()
    const onExpired = vi.fn()
    subscribeSessionUpdate(onUpdated)
    subscribeSessionExpired(onExpired)

    let refreshCount = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/auth/refresh')) {
        refreshCount += 1
        return new Response(
          JSON.stringify({
            access_token: 'fresh-jwt',
            token_type: 'bearer',
            expires_in: 1800,
            user: {
              user_id: 'u-1',
              email: 'officer@example.invalid',
              full_name: 'Officer One',
              role: 'OFFICER',
              department_id: 'D001',
              can_handle_sensitive: false,
              is_active: true,
              created_at: '2026-12-29T00:00:00Z',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }

      const authHeader = new Headers(init?.headers).get('Authorization')
      if (authHeader === 'Bearer fresh-jwt') {
        return new Response(JSON.stringify({ ok: true, url }), { status: 200 })
      }
      return new Response(JSON.stringify({ detail: 'Could not validate credentials.' }), {
        status: 401,
      })
    })
    vi.stubGlobal('fetch', fetchMock)

    const [r1, r2, r3] = await Promise.all([
      fetchWithAuthRefresh('/api/v1/officer/dashboard', {}, 'stale-jwt'),
      fetchWithAuthRefresh('/api/v1/officer/grievances', {}, 'stale-jwt'),
      fetchWithAuthRefresh('/api/v1/sla/alerts', {}, 'stale-jwt'),
    ])

    expect(r1.status).toBe(200)
    expect(r2.status).toBe(200)
    expect(r3.status).toBe(200)
    expect(refreshCount).toBe(1)
    expect(onUpdated).toHaveBeenCalledTimes(1)
    expect(onExpired).not.toHaveBeenCalled()
  })

  it('notifies expired listeners and returns 401 when refresh fails', async () => {
    const onExpired = vi.fn()
    subscribeSessionExpired(onExpired)

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/auth/refresh')) {
        return new Response(JSON.stringify({ detail: 'Refresh token expired.' }), { status: 401 })
      }
      return new Response(JSON.stringify({ detail: 'Expired access token' }), { status: 401 })
    })
    vi.stubGlobal('fetch', fetchMock)

    const resp = await fetchWithAuthRefresh('/api/v1/officer/dashboard', {}, 'stale-jwt')
    expect(resp.status).toBe(401)
    expect(onExpired).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('does not trigger refresh on /auth/login 401', async () => {
    const fetchMock = vi.fn(async () => new Response('Unauthorized', { status: 401 }))
    vi.stubGlobal('fetch', fetchMock)

    const resp = await fetchWithAuthRefresh('/api/v1/auth/login', { method: 'POST' })
    expect(resp.status).toBe(401)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('restoreSession falls back to refreshAccessToken on 401 from /auth/me', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/api/v1/auth/me')) {
        return new Response('Unauthorized', { status: 401 })
      }
      return new Response(
        JSON.stringify({
          access_token: 'restored-jwt',
          token_type: 'bearer',
          expires_in: 1800,
          user: {
            user_id: 'u-2',
            email: 'citizen@example.invalid',
            full_name: 'Citizen Two',
            role: 'CITIZEN',
            department_id: null,
            can_handle_sensitive: false,
            is_active: true,
            created_at: '2026-12-29T00:00:00Z',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    })
    vi.stubGlobal('fetch', fetchMock)

    const session = await restoreSession()
    expect(session?.access_token).toBe('restored-jwt')
    expect(session?.user.role).toBe('CITIZEN')
  })
})
