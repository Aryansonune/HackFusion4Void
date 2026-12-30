import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  classifySubmissionError,
  listPendingSubmissions,
  putPendingSubmission,
  saveLocalDraft,
} from '../lib/offlineOutbox.ts'
import { ApiClientError } from '../api/intakeClient.ts'
import { IntakeWorkspace } from './IntakeWorkspace.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const LANGS = {
  speech_provider: 'mock',
  items: [
    {
      language_code: 'en',
      language_name: 'English',
      native_label: 'English',
      text_understanding_supported: true,
      speech_recognition_status: 'DOCUMENTED',
      notes: '',
    },
  ],
}

const CATS = {
  items: [
    {
      category_id: 'C003',
      category: 'Water Supply',
      subcategory: 'Pipe leakage',
      responsible_department_id: 'D002',
      responsible_department: 'Water Supply Department',
      sla_days: 3,
      default_priority: 'MEDIUM',
      requires_human_review: false,
    },
  ],
  total: 1,
  limit: 100,
  offset: 0,
}

const SERVER_DRAFT = {
  draft_id: 'draft-server-123',
  status: 'READY_FOR_REVIEW',
  turn_count: 2,
  candidate_category_id: 'C003',
  candidate_category_name: 'Water Supply',
  candidate_subcategory: 'Pipe leakage',
  candidate_department_name: 'Water Supply Department',
  candidate_requires_human_review: false,
  title: 'Server saved pipe leak',
  complaint_text: 'Main water line leaking near bus stand in Vazirabad.',
  original_text: 'Main water line leaking near bus stand in Vazirabad.',
  transcript_text: null,
  detected_language: 'en',
  language_confidence: 0.95,
  language_uncertainty_reason: null,
  citizen_confirmed_language: 'en',
  broad_location_taluka: 'Nanded',
  broad_location_locality: 'Vazirabad',
  location_district: null,
  location_state: null,
  location_uncertainty_note: null,
  suggested_urgency: 'MEDIUM',
  urgency_evidence: null,
  extraction_confidence: 0.91,
  missing_details: [],
  clarification_questions: [],
  uncertainties: [],
  ready_for_confirmation: true,
  submitted_grievance_id: null,
  created_at: '2026-12-30T00:00:00Z',
  updated_at: '2026-12-30T00:01:00Z',
  confirmed_at: null,
  turns: [
    {
      turn_id: 't-1',
      turn_index: 1,
      role: 'CITIZEN',
      input_modality: 'TEXT',
      message_text: 'Main water line leaking near bus stand in Vazirabad.',
      transcript_text: null,
      detected_language: 'en',
      audio_mime_type: null,
      audio_duration_seconds: null,
      speech_provider: null,
      created_at: '2026-12-30T00:00:00Z',
    },
  ],
}

describe('Extension 5 — Offline retry classification & draft recovery', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('classifies every error category accurately without mislabeling transient errors as CONFLICT', () => {
    expect(classifySubmissionError(new TypeError('Failed to fetch')).status).toBe('PENDING_SYNC')
    expect(classifySubmissionError(new TypeError('Failed to fetch')).autoRetry).toBe(true)

    const abortErr = Object.assign(new Error('Request aborted'), { name: 'AbortError' })
    expect(classifySubmissionError(abortErr).status).toBe('PENDING_SYNC')
    expect(classifySubmissionError(abortErr).autoRetry).toBe(true)
    expect(classifySubmissionError(new ApiClientError('Timeout', 408)).status).toBe('PENDING_SYNC')

    for (const code of [500, 502, 503, 504]) {
      const c = classifySubmissionError(new ApiClientError('Server down', code))
      expect(c.status).toBe('RETRYABLE_ERROR')
      expect(c.autoRetry).toBe(true)
    }

    const auth = classifySubmissionError(new ApiClientError('Expired', 401))
    expect(auth.status).toBe('AUTH_REQUIRED')
    expect(auth.autoRetry).toBe(false)

    const forbidden = classifySubmissionError(new ApiClientError('Denied', 403))
    expect(forbidden.status).toBe('FORBIDDEN')
    expect(forbidden.autoRetry).toBe(false)

    const conflict = classifySubmissionError(new ApiClientError('Mismatch', 409))
    expect(conflict.status).toBe('CONFLICT')
    expect(conflict.autoRetry).toBe(false)

    for (const code of [400, 422]) {
      const val = classifySubmissionError(new ApiClientError('Invalid input', code))
      expect(val.status).toBe('VALIDATION_ERROR')
      expect(val.autoRetry).toBe(false)
    }
  })

  it('resumes the original server draft via GET /api/v1/intake/drafts/{id} without creating a duplicate draft', async () => {
    const email = 'resume-test@ext5.local'
    await saveLocalDraft({
      userKey: email,
      draftId: 'draft-server-123',
      messageInput: 'Follow-up note',
      categoryId: 'C003',
      title: 'Edited local title before refresh',
      description: 'Main water line leaking near bus stand in Vazirabad.',
      transcript: '',
      confirmedLanguage: 'en',
      taluka: 'Nanded',
      locality: 'Vazirabad',
      district: '',
      stateName: '',
      idempotencyKey: 'ui-fixed-key-123',
      savedAt: '2026-12-30T00:02:00Z',
    })

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(LANGS)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(CATS)
      if (url === '/api/v1/intake/drafts/draft-server-123' && method === 'GET') {
        return jsonResponse(SERVER_DRAFT)
      }
      if (url === '/api/v1/intake/drafts/draft-server-123/turns' && method === 'POST') {
        return jsonResponse({ ...SERVER_DRAFT, turn_count: 3 })
      }
      if (url.includes('/communications')) return jsonResponse({ items: [] })
      if (url === '/api/v1/grievances?limit=50') return jsonResponse({ items: [] })
      return jsonResponse({ detail: `Unexpected ${method} ${url}` }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<IntakeWorkspace token="tok-1" userEmail={email} onSignOut={() => {}} />)

    const resumeBtn = await screen.findByRole('button', { name: 'Resume Saved Draft' })
    fireEvent.click(resumeBtn)

    await waitFor(() => {
      expect(screen.getByDisplayValue('Edited local title before refresh')).toBeTruthy()
    })
    expect(screen.getByText(/draft-server-123/)).toBeTruthy()

    // Verify GET original draft was called and NO POST /api/v1/intake/drafts duplicate creation occurred
    const calledUrls = fetchMock.mock.calls.map((c) => `${c[1]?.method ?? 'GET'} ${String(c[0])}`)
    expect(calledUrls).toContain('GET /api/v1/intake/drafts/draft-server-123')
    expect(calledUrls).not.toContain('POST /api/v1/intake/drafts')
  })

  it('preserves exact Idempotency-Key across retry and handles 500, 401, and idempotent replay', async () => {
    const email = 'retry-key@ext5.local'
    const fixedKey = 'ui-immutable-key-999'
    await putPendingSubmission({
      idempotencyKey: fixedKey,
      userKey: email,
      draftId: 'draft-server-123',
      title: 'Pipe leak retry item',
      categoryId: 'C003',
      taluka: 'Nanded',
      locality: 'Vazirabad',
      status: 'PENDING_SYNC',
      attempts: 1,
      lastError: 'Connection lost',
      serverGrievanceId: null,
      isIdempotentReplay: false,
      createdAt: '2026-12-30T00:00:00Z',
      updatedAt: '2026-12-30T00:00:00Z',
    })

    let confirmCallCount = 0
    const seenKeys: string[] = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(LANGS)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(CATS)
      if (url === '/api/v1/grievances?limit=50') return jsonResponse({ items: [] })
      if (url === '/api/v1/intake/drafts/draft-server-123/confirm' && method === 'POST') {
        confirmCallCount += 1
        const hdrs = new Headers(init?.headers)
        seenKeys.push(hdrs.get('Idempotency-Key') ?? '')
        if (confirmCallCount === 1) return jsonResponse({ detail: 'Internal error' }, 500)
        if (confirmCallCount === 2) return jsonResponse({ detail: 'Expired token' }, 401)
        return jsonResponse({
          draft: { ...SERVER_DRAFT, status: 'CONFIRMED_SUBMITTED' },
          grievance: {
            grievance_id: 'gid-replayed-123',
            status: 'SUBMITTED',
            policy_department_name: 'Water Supply Department',
            policy_requires_human_review: false,
            input_language: 'en',
          },
          is_idempotent_replay: true,
        })
      }
      if (url.includes('/communications')) return jsonResponse({ items: [] })
      return jsonResponse({ detail: `Unexpected ${method} ${url}` }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<IntakeWorkspace token="tok-1" userEmail={email} onSignOut={() => {}} />)

    // 1st retry -> HTTP 500 -> RETRYABLE_ERROR (NOT CONFLICT)
    fireEvent.click(await screen.findByRole('button', { name: 'Retry Now' }))
    await waitFor(() => {
      expect(screen.getByText('RETRYABLE_ERROR')).toBeTruthy()
    })

    // 2nd retry -> HTTP 401 -> AUTH_REQUIRED (NOT CONFLICT)
    fireEvent.click(screen.getByRole('button', { name: 'Retry Now' }))
    await waitFor(() => {
      expect(screen.getByText('AUTH_REQUIRED')).toBeTruthy()
    })

    // 3rd retry -> idempotent replay succeeds with same grievance ID (shown in banner & receipt)
    fireEvent.click(screen.getByRole('button', { name: 'Retry Now' }))
    await waitFor(() => {
      expect(screen.getAllByText(/gid-replayed-123/).length).toBeGreaterThanOrEqual(1)
    })
    expect(screen.getByText(/Already received! Returning existing grievance/)).toBeTruthy()

    expect(seenKeys).toEqual([fixedKey, fixedKey, fixedKey])
    expect(await listPendingSubmissions(email)).toEqual([])
  })

  it('persists pending outbox entry BEFORE confirmIntakeDraft network call resolves or rejects', async () => {
    const email = 'pre-persist@ext5.local'
    await saveLocalDraft({
      userKey: email,
      draftId: 'draft-server-123',
      messageInput: '',
      categoryId: 'C003',
      title: 'Server saved pipe leak',
      description: 'Main water line leaking near bus stand in Vazirabad.',
      transcript: '',
      confirmedLanguage: 'en',
      taluka: 'Nanded',
      locality: 'Vazirabad',
      district: '',
      stateName: '',
      idempotencyKey: 'ui-pre-persist-key',
      savedAt: '2026-12-30T00:02:00Z',
    })

    let persistedDuringFlight: number | null = null
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(LANGS)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(CATS)
      if (url === '/api/v1/intake/drafts/draft-server-123' && method === 'GET') {
        return jsonResponse(SERVER_DRAFT)
      }
      if (url === '/api/v1/intake/drafts/draft-server-123/confirm' && method === 'POST') {
        const itemsNow = await listPendingSubmissions(email)
        persistedDuringFlight = itemsNow.length
        throw new TypeError('Failed to fetch')
      }
      if (url.includes('/communications')) return jsonResponse({ items: [] })
      if (url === '/api/v1/grievances?limit=50') return jsonResponse({ items: [] })
      return jsonResponse({ detail: `Unexpected ${method} ${url}` }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<IntakeWorkspace token="tok-1" userEmail={email} onSignOut={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Resume Saved Draft' }))
    await waitFor(() => expect(screen.getByText(/draft-server-123/)).toBeTruthy())

    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm & Submit Grievance' }))

    await waitFor(() => {
      expect(screen.getByText('PENDING_SYNC')).toBeTruthy()
    })
    expect(persistedDuringFlight).toBe(1)
  })
})
