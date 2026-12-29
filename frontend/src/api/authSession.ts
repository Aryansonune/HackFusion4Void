import type { AuthTokenResponse } from '../types/intake.ts'

type SessionUpdateListener = (session: AuthTokenResponse) => void
type SessionExpiredListener = () => void

const updateListeners = new Set<SessionUpdateListener>()
const expiredListeners = new Set<SessionExpiredListener>()

let refreshInFlight: Promise<AuthTokenResponse | null> | null = null

export function subscribeSessionUpdate(listener: SessionUpdateListener): () => void {
  updateListeners.add(listener)
  return () => {
    updateListeners.delete(listener)
  }
}

export function subscribeSessionExpired(listener: SessionExpiredListener): () => void {
  expiredListeners.add(listener)
  return () => {
    expiredListeners.delete(listener)
  }
}

function notifySessionUpdated(session: AuthTokenResponse): void {
  for (const listener of updateListeners) {
    listener(session)
  }
}

function notifySessionExpired(): void {
  for (const listener of expiredListeners) {
    listener()
  }
}

function isAuthCredentialEndpoint(input: RequestInfo | URL): boolean {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
  return url.includes('/api/v1/auth/login') || url.includes('/api/v1/auth/refresh')
}

export async function refreshAccessToken(): Promise<AuthTokenResponse | null> {
  if (refreshInFlight) {
    return refreshInFlight
  }

  refreshInFlight = (async () => {
    try {
      const resp = await fetch('/api/v1/auth/refresh', {
        method: 'POST',
        credentials: 'include',
      })
      if (!resp.ok) {
        return null
      }
      const data = (await resp.json()) as Partial<AuthTokenResponse> | null
      if (!data?.user?.user_id || !data?.user?.role) {
        return null
      }
      const session = data as AuthTokenResponse
      notifySessionUpdated(session)
      return session
    } catch {
      return null
    } finally {
      refreshInFlight = null
    }
  })()

  return refreshInFlight
}

function buildRequestHeaders(
  baseHeaders: HeadersInit | undefined,
  token: string | undefined,
  overrideToken?: boolean,
): Record<string, string> {
  const result: Record<string, string> = {}
  if (baseHeaders instanceof Headers) {
    baseHeaders.forEach((value, key) => {
      result[key] = value
    })
  } else if (Array.isArray(baseHeaders)) {
    for (const [key, value] of baseHeaders) {
      result[key] = value
    }
  } else if (baseHeaders) {
    Object.assign(result, baseHeaders)
  }

  const hasAuth = Object.keys(result).some((k) => k.toLowerCase() === 'authorization')
  if (overrideToken) {
    for (const k of Object.keys(result)) {
      if (k.toLowerCase() === 'authorization') {
        delete result[k]
      }
    }
    if (token) {
      result.Authorization = `Bearer ${token}`
    }
  } else if (token && !hasAuth) {
    result.Authorization = `Bearer ${token}`
  }

  return result
}

export async function fetchWithAuthRefresh(
  input: RequestInfo | URL,
  init: RequestInit = {},
  token?: string,
): Promise<Response> {
  const headers = buildRequestHeaders(init.headers, token)

  const firstResp = await fetch(input, {
    ...init,
    credentials: init.credentials ?? 'include',
    headers,
  })

  if (firstResp.status !== 401 || isAuthCredentialEndpoint(input)) {
    return firstResp
  }

  const refreshed = await refreshAccessToken()
  if (!refreshed) {
    notifySessionExpired()
    return firstResp
  }

  const retryHeaders = buildRequestHeaders(init.headers, refreshed.access_token || undefined, true)

  return fetch(input, {
    ...init,
    credentials: init.credentials ?? 'include',
    headers: retryHeaders,
  })
}

export function _resetAuthSessionForTests(): void {
  updateListeners.clear()
  expiredListeners.clear()
  refreshInFlight = null
}
