import { fetchWithAuthRefresh } from './authSession.ts'
import { ApiClientError } from './intakeClient.ts'

export type Row = Record<string, unknown>

export interface PaginatedResult {
  items: Row[]
  total: number
  limit: number
  offset: number
}

async function request<T>(token: string, url: string, method = 'GET', body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const resp = await fetchWithAuthRefresh(
    url,
    {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    },
    token,
  )
  if (!resp.ok) {
    let detail = `Request failed with status ${resp.status}.`
    try {
      const data = await resp.json()
      if (typeof data.detail === 'string') detail = data.detail
      else if (Array.isArray(data.detail)) {
        detail = data.detail
          .map((d: { loc?: string[]; msg: string }) => `${d.loc?.join('.') ?? ''} ${d.msg}`)
          .join('; ')
      }
    } catch {
      /* non-JSON body */
    }
    throw new ApiClientError(detail, resp.status)
  }
  return (await resp.json()) as T
}

export async function list(token: string, path: string, limit = 100): Promise<Row[]> {
  const sep = path.includes('?') ? '&' : '?'
  const data = await request<Row[] | { items?: Row[] }>(token, `/api/v1/${path}${sep}limit=${limit}`)
  const items = Array.isArray(data) ? data : data.items
  if (!items) throw new ApiClientError('Unexpected response shape.', 200)
  return items
}

export async function listPaged(
  token: string,
  path: string,
  params: Record<string, string | number | boolean | undefined> = {},
): Promise<PaginatedResult> {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '') qs.set(k, String(v))
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  const data = await request<{ items?: Row[]; total?: number; limit?: number; offset?: number }>(
    token,
    `/api/v1/${path}${suffix}`,
  )
  const items = Array.isArray(data) ? data : (data.items ?? [])
  return {
    items,
    total: typeof data.total === 'number' ? data.total : items.length,
    limit: typeof data.limit === 'number' ? data.limit : items.length,
    offset: typeof data.offset === 'number' ? data.offset : 0,
  }
}

export const getOne = (token: string, path: string) => request<Row>(token, `/api/v1/${path}`)

export const createUser = (token: string, body: Row) =>
  request<Row>(token, '/api/v1/admin/users', 'POST', body)

export const updateUser = (token: string, id: string, body: Row) =>
  request<Row>(token, `/api/v1/admin/users/${encodeURIComponent(id)}`, 'PATCH', body)

export const listAdminGrievances = (
  token: string,
  params: {
    status?: string
    department_id?: string
    category_id?: string
    policy_sensitive?: boolean
    unassigned_only?: boolean
    limit?: number
    offset?: number
  } = {},
) => listPaged(token, 'admin/grievances', params)

export const getAdminGrievanceDetail = (token: string, grievanceId: string) =>
  request<Row>(token, `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}`)

export const listAuditLogs = (
  token: string,
  params: {
    action?: string
    actor_type?: string
    resource_type?: string
    outcome?: string
    retention_class?: string
    from_at?: string
    to_at?: string
    limit?: number
    offset?: number
  } = {},
) => listPaged(token, 'admin/audit-logs', params)

export const getAuditLogDetail = (token: string, auditId: string) =>
  request<Row>(token, `/api/v1/admin/audit-logs/${encodeURIComponent(auditId)}`)

export const getKnowledgeDiagnostics = (token: string) =>
  request<Row>(token, '/api/v1/admin/knowledge/diagnostics')

export const listKnowledgeDocuments = (token: string) =>
  request<{ items: Row[]; total: number }>(token, '/api/v1/admin/knowledge/documents')

export const ingestKnowledgeDocument = (token: string, body: Row) =>
  request<Row>(token, '/api/v1/admin/knowledge/documents', 'POST', body)

export const searchKnowledge = (
  token: string,
  body: {
    query: string
    department_id?: string
    category_id?: string
    top_k?: number
    include_historical_cases?: boolean
    historical_top_k?: number
  },
) => request<Row>(token, '/api/v1/knowledge/search', 'POST', body)

export const listDuplicateGroups = (
  token: string,
  params: { department_id?: string; status?: string; limit?: number; offset?: number } = {},
) => listPaged(token, 'duplicate-groups', params)

export const getDuplicateGroupDetail = (token: string, groupId: string) =>
  request<Row>(token, `/api/v1/duplicate-groups/${encodeURIComponent(groupId)}`)

export const detectGrievanceDuplicates = (token: string, grievanceId: string) =>
  request<Row>(
    token,
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/duplicates/detect`,
    'POST',
    {},
  )

export const listGrievanceTriage = (token: string, grievanceId: string) =>
  request<{ items: Row[]; total: number }>(
    token,
    `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}/triage`,
  )

export const runGrievanceTriage = (token: string, grievanceId: string) =>
  request<Row>(
    token,
    `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}/triage`,
    'POST',
    {},
  )

export async function fetchHealthStatus(): Promise<Row> {
  const resp = await fetch('/health', { credentials: 'include' })
  if (!resp.ok) throw new ApiClientError(`Health check failed (${resp.status})`, resp.status)
  return (await resp.json()) as Row
}
