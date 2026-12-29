import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'
import { ApiClientError, confirmIntakeDraft, fetchIntakeDraft } from '../../api/intakeClient.ts'
import {
  clearLocalDraft,
  listPendingSubmissions,
  putPendingSubmission,
  removePendingSubmission,
  saveLocalDraft,
} from '../../lib/offlineOutbox.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'

vi.mock('../../api/intakeClient.ts', async () => {
  const actual = await vi.importActual<typeof import('../../api/intakeClient.ts')>(
    '../../api/intakeClient.ts',
  )
  return {
    ...actual,
    fetchCategories: vi.fn(() => Promise.resolve([])),
    fetchIntakeDraft: vi.fn(() => Promise.reject(new Error('not found'))),
    createTextIntakeDraft: vi.fn(() => new Promise(() => {})),
    patchIntakeDraft: vi.fn(),
    confirmIntakeDraft: vi.fn(),
    uploadVoiceIntake: vi.fn(),
    analyzeIntakeImages: vi.fn(),
    uploadCitizenEvidence: vi.fn(() =>
      Promise.resolve({ grievance_id: 'g1', uploaded_count: 1, items: [] }),
    ),
  }
})

vi.mock('leaflet', () => {
  const map = {
    setView: () => map,
    on: () => map,
    once: () => map,
    off: () => map,
    remove() {},
    panTo() {},
    flyTo() {},
    getZoom: () => 15,
  }
  const layer = {
    addTo: () => layer,
    on: () => layer,
    setLatLng: () => layer,
    getLatLng: () => ({ lat: 1, lng: 2 }),
    remove() {},
  }
  return {
    default: {
      map: () => map,
      tileLayer: () => layer,
      marker: () => layer,
      divIcon: () => ({}),
    },
  }
})

const EMAIL = 'cz-ext5@local.test'
const FIXED_KEY = 'cz-immutable-key-42'

afterEach(async () => {
  cleanup()
  localStorage.clear()
  await clearLocalDraft(EMAIL)
  await removePendingSubmission(FIXED_KEY)
  vi.clearAllMocks()
})

describe('CitizenAssistant — Extension 5 live portal integration', () => {
  test('shows offline banner on disconnect and hydrates saved server draftId on mount', async () => {
    await saveLocalDraft({
      userKey: EMAIL,
      draftId: 'srv-draft-77',
      messageInput: 'Water leak',
      categoryId: 'C003',
      title: 'Water leak near stand',
      description: 'Water leak near stand',
      transcript: '',
      confirmedLanguage: 'en',
      taluka: 'Nanded',
      locality: 'Vazirabad',
      district: '',
      stateName: '',
      idempotencyKey: FIXED_KEY,
      savedAt: '2026-12-30T00:00:00Z',
    })
    vi.mocked(fetchIntakeDraft).mockResolvedValueOnce({
      draft_id: 'srv-draft-77',
      status: 'READY_FOR_REVIEW',
      candidate_category_id: 'C003',
      turns: [],
    } as never)

    render(
      <CitizenAssistant
        token="tok"
        preset=""
        userEmail={EMAIL}
        userName="Citizen"
        lang="en"
        grievances={[]}
        onOpen={() => {}}
        onSubmitted={() => {}}
      />,
    )

    await waitFor(() => {
      expect(fetchIntakeDraft).toHaveBeenCalledWith('tok', 'srv-draft-77')
    })

    fireEvent(window, new Event('offline'))
    expect(screen.getByText(/Offline mode — drafts are auto-saved on this device/)).toBeTruthy()
  })

  test('renders pending outbox queue, preserves Idempotency-Key across 500/401/replay, and auto-retries on reconnect', async () => {
    await putPendingSubmission({
      idempotencyKey: FIXED_KEY,
      userKey: EMAIL,
      draftId: 'srv-draft-77',
      title: 'Vazirabad pipe leak',
      categoryId: 'C003',
      taluka: 'Nanded',
      locality: 'Vazirabad',
      status: 'PENDING_SYNC',
      attempts: 1,
      lastError: 'Connection dropped',
      serverGrievanceId: null,
      isIdempotentReplay: false,
      createdAt: '2026-12-30T00:00:00Z',
      updatedAt: '2026-12-30T00:00:00Z',
    })

    const onSubmitted = vi.fn()
    vi.mocked(confirmIntakeDraft)
      .mockRejectedValueOnce(new ApiClientError('Server down', 500))
      .mockRejectedValueOnce(new ApiClientError('Expired session', 401))
      .mockResolvedValueOnce({
        draft: { draft_id: 'srv-draft-77', status: 'CONFIRMED_SUBMITTED' },
        grievance: { grievance_id: 'gid-cz-replay-77', status: 'SUBMITTED' },
        is_idempotent_replay: true,
      } as never)

    render(
      <CitizenAssistant
        token="tok"
        preset=""
        userEmail={EMAIL}
        userName="Citizen"
        lang="en"
        grievances={[]}
        onOpen={() => {}}
        onSubmitted={onSubmitted}
      />,
    )

    await screen.findByText(/Pending Offline Submissions \(1\)/)

    // Online event auto-retries PENDING_SYNC -> gets 500 -> RETRYABLE_ERROR
    fireEvent(window, new Event('online'))
    await waitFor(() => {
      expect(screen.getByText('RETRYABLE_ERROR')).toBeTruthy()
    })

    // Manual Retry Now -> gets 401 -> AUTH_REQUIRED
    fireEvent.click(screen.getByRole('button', { name: 'Retry Now' }))
    await waitFor(() => {
      expect(screen.getByText('AUTH_REQUIRED')).toBeTruthy()
    })

    // Online event must NOT auto-retry AUTH_REQUIRED
    fireEvent(window, new Event('online'))
    expect(confirmIntakeDraft).toHaveBeenCalledTimes(2)

    // Manual Retry Now after re-auth -> idempotent replay succeeds with same key
    fireEvent.click(screen.getByRole('button', { name: 'Retry Now' }))
    await waitFor(() => {
      expect(onSubmitted).toHaveBeenCalledTimes(1)
    })
    expect(onSubmitted).toHaveBeenCalledWith(
      expect.objectContaining({ grievance_id: 'gid-cz-replay-77' }),
    )
    expect(vi.mocked(confirmIntakeDraft).mock.calls).toEqual([
      ['tok', 'srv-draft-77', FIXED_KEY],
      ['tok', 'srv-draft-77', FIXED_KEY],
      ['tok', 'srv-draft-77', FIXED_KEY],
    ])
    expect(await listPendingSubmissions(EMAIL)).toEqual([])
  })
})
