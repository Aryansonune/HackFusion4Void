import { ApiClientError } from './intakeClient.ts'
import type {
  AdminAdjudicatePayload,
  OperationalGrievanceDetail,
  OperationalGrievanceListResponse,
  SlaAlertListResponse,
  SlaEscalationResponse,
} from '../types/operations.ts'

async function parseErrorDetail(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: unknown }
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail
    }
    if (Array.isArray(data?.detail)) {
      return data.detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg: unknown }).msg)
          }
          return JSON.stringify(item)
        })
        .join('; ')
    }
  } catch {
    // Ignore non-JSON error bodies safely
  }
  return `Request failed with status ${resp.status}.`
}

async function opsRequest<T>(
  url: string,
  options: { method?: string; token: string; body?: unknown },
): Promise<T> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${options.token}`,
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }
  const resp = await fetch(url, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })
  if (!resp.ok) {
    throw new ApiClientError(await parseErrorDetail(resp), resp.status)
  }
  return (await resp.json()) as T
}

export async function fetchSlaAlerts(token: string): Promise<SlaAlertListResponse> {
  return opsRequest<SlaAlertListResponse>('/api/v1/sla/alerts', { token })
}

export async function dispatchMockEscalation(
  token: string,
  grievanceId: string,
): Promise<SlaEscalationResponse> {
  return opsRequest<SlaEscalationResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/escalate`,
    { method: 'POST', token },
  )
}

export async function fetchDisputedGrievances(
  token: string,
  role: 'OFFICER' | 'ADMIN',
): Promise<OperationalGrievanceListResponse> {
  const base =
    role === 'ADMIN'
      ? '/api/v1/admin/grievances?status=DISPUTED'
      : '/api/v1/officer/grievances?status=DISPUTED'
  return opsRequest<OperationalGrievanceListResponse>(base, { token })
}

export async function fetchOperationalGrievanceDetail(
  token: string,
  role: 'OFFICER' | 'ADMIN',
  grievanceId: string,
): Promise<OperationalGrievanceDetail> {
  const base =
    role === 'ADMIN'
      ? `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}`
      : `/api/v1/officer/grievances/${encodeURIComponent(grievanceId)}`
  return opsRequest<OperationalGrievanceDetail>(base, { token })
}

export async function adjudicateDisputedGrievance(
  token: string,
  grievanceId: string,
  payload: AdminAdjudicatePayload,
): Promise<OperationalGrievanceDetail> {
  return opsRequest<OperationalGrievanceDetail>(
    `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}/adjudicate`,
    { method: 'POST', token, body: payload },
  )
}
