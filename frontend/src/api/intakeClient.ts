import type {
  AuthTokenResponse,
  CategoryOption,
  IntakeConfirmSubmitResponse,
  IntakeDraft,
  IntakeDraftPatchPayload,
  SupportedLanguagesResponse,
} from '../types/intake.ts'
import type {
  CitizenCommunicationListResponse,
  CitizenGrievanceSummary,
} from '../types/operations.ts'

export class ApiClientError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiClientError'
    this.status = status
  }
}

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

async function jsonRequest<T>(
  url: string,
  options: {
    method?: string
    token?: string
    body?: unknown
    headers?: Record<string, string>
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.headers ?? {}),
  }
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`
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

export async function loginCitizen(email: string, password: string): Promise<AuthTokenResponse> {
  return jsonRequest<AuthTokenResponse>('/api/v1/auth/login', {
    method: 'POST',
    body: { email, password },
  })
}

export async function registerCitizen(
  email: string,
  fullName: string,
  password: string,
): Promise<void> {
  await jsonRequest('/api/v1/auth/register', {
    method: 'POST',
    body: { email, full_name: fullName, password },
  })
}

export async function fetchCategories(token: string): Promise<CategoryOption[]> {
  const res = await jsonRequest<{ items: CategoryOption[] }>('/api/v1/categories?limit=100', {
    token,
  })
  return res.items
}

export async function fetchSupportedLanguages(token: string): Promise<SupportedLanguagesResponse> {
  return jsonRequest<SupportedLanguagesResponse>('/api/v1/intake/languages', { token })
}

export async function createTextIntakeDraft(
  token: string,
  messageText: string,
  preferredLanguage?: string,
): Promise<IntakeDraft> {
  return jsonRequest<IntakeDraft>('/api/v1/intake/drafts', {
    method: 'POST',
    token,
    body: {
      message_text: messageText,
      preferred_language: preferredLanguage || null,
    },
  })
}

export async function appendTextIntakeTurn(
  token: string,
  draftId: string,
  messageText: string,
  preferredLanguage?: string,
): Promise<IntakeDraft> {
  return jsonRequest<IntakeDraft>(`/api/v1/intake/drafts/${encodeURIComponent(draftId)}/turns`, {
    method: 'POST',
    token,
    body: {
      message_text: messageText,
      preferred_language: preferredLanguage || null,
    },
  })
}

export async function uploadVoiceIntake(
  token: string,
  audioBlob: Blob,
  filename: string,
  options: {
    draftId?: string | null
    languageHint?: string | null
    durationSeconds?: number | null
  } = {},
): Promise<IntakeDraft> {
  const form = new FormData()
  form.append('audio_file', audioBlob, filename)
  if (options.languageHint) {
    form.append('language_hint', options.languageHint)
  }
  if (options.durationSeconds !== null && options.durationSeconds !== undefined) {
    form.append('duration_seconds', String(options.durationSeconds))
  }

  const endpoint = options.draftId
    ? `/api/v1/intake/drafts/${encodeURIComponent(options.draftId)}/voice`
    : '/api/v1/intake/drafts/voice'

  const resp = await fetch(endpoint, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
    },
    body: form,
  })
  if (!resp.ok) {
    throw new ApiClientError(await parseErrorDetail(resp), resp.status)
  }
  return (await resp.json()) as IntakeDraft
}

export async function patchIntakeDraft(
  token: string,
  draftId: string,
  patch: IntakeDraftPatchPayload,
): Promise<IntakeDraft> {
  return jsonRequest<IntakeDraft>(`/api/v1/intake/drafts/${encodeURIComponent(draftId)}`, {
    method: 'PATCH',
    token,
    body: patch,
  })
}

export async function confirmIntakeDraft(
  token: string,
  draftId: string,
  idempotencyKey: string,
): Promise<IntakeConfirmSubmitResponse> {
  return jsonRequest<IntakeConfirmSubmitResponse>(
    `/api/v1/intake/drafts/${encodeURIComponent(draftId)}/confirm`,
    {
      method: 'POST',
      token,
      headers: {
        'Idempotency-Key': idempotencyKey,
      },
      body: { confirm_submission: true },
    },
  )
}

export async function fetchMyGrievances(
  token: string,
): Promise<CitizenGrievanceSummary[]> {
  const res = await jsonRequest<{ items: CitizenGrievanceSummary[] }>(
    '/api/v1/grievances?limit=50',
    { token },
  )
  return res.items
}

export async function fetchCitizenGrievanceCommunications(
  token: string,
  grievanceId: string,
): Promise<CitizenCommunicationListResponse> {
  return jsonRequest<CitizenCommunicationListResponse>(
    `/api/v1/citizen/grievances/${encodeURIComponent(grievanceId)}/communications`,
    { token },
  )
}
