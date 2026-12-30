import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as intakeClient from '../../api/intakeClient.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'

vi.mock('../../api/intakeClient.ts', () => ({
  autoTriageComplaint: vi.fn(),
  fetchCategories: vi.fn(() => Promise.resolve([])),
  fetchIntakeDraft: vi.fn(() => Promise.reject(new Error('not found'))),
  createTextIntakeDraft: vi.fn(() => new Promise(() => {})),
  patchIntakeDraft: vi.fn(),
  confirmIntakeDraft: vi.fn(),
  uploadVoiceIntake: vi.fn(),
  analyzeIntakeImages: vi.fn(),
  uploadCitizenEvidence: vi.fn(() => Promise.resolve({ grievance_id: 'g1', uploaded_count: 1, items: [] })),
  reverseGeocodeCoordinates: vi.fn(),
}))

vi.mock('leaflet', () => {
  const mapInstance = {
    setView: () => mapInstance,
    on: () => mapInstance,
    getZoom: () => 13,
    remove: () => {},
  }
  return {
    default: {
      map: () => mapInstance,
      tileLayer: () => ({ addTo: () => ({}) }),
      marker: () => ({ addTo: () => ({ setLatLng: () => ({}) }) }),
    },
  }
})

const MOCK_CATEGORIES = [
  {
    category_id: 'C004',
    category: 'Water Supply',
    subcategory: 'Irregular water supply',
    responsible_department_id: 'D002',
    responsible_department: 'Water Supply Department',
    sla_days: 5,
    default_priority: 'MEDIUM',
    requires_human_review: false,
  },
]

describe('CitizenAssistant Phase 1 AI auto-triage', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    vi.spyOn(intakeClient, 'fetchCategories').mockResolvedValue(MOCK_CATEGORIES)
    vi.spyOn(intakeClient, 'createTextIntakeDraft').mockResolvedValue({
      draft_id: 'draft-1',
      status: 'ACTIVE',
      turn_count: 1,
      candidate_category_id: 'C004',
      candidate_category_name: 'Water Supply',
      candidate_subcategory: 'Irregular water supply',
      candidate_department_name: 'Water Supply Department',
      candidate_requires_human_review: false,
      title: 'No water supply at residence',
      complaint_text: 'Mere ghar mein paani nahi aa raha.',
      original_text: 'Mere ghar mein paani nahi aa raha.',
      transcript_text: null,
      detected_language: 'hi',
      language_confidence: 0.9,
      language_uncertainty_reason: null,
      citizen_confirmed_language: null,
      broad_location_taluka: null,
      broad_location_locality: null,
      location_district: null,
      location_state: null,
      location_uncertainty_note: null,
      suggested_urgency: 'HIGH',
      urgency_evidence: null,
      extraction_confidence: 0.9,
      missing_details: [],
      clarification_questions: [],
      uncertainties: [],
      ready_for_confirmation: false,
      submitted_grievance_id: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      confirmed_at: null,
      turns: [],
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('automatically triggers debounced AI triage, shows AI Summary Card, supports Edit and Continue to Location', async () => {
    const spy = vi.spyOn(intakeClient, 'autoTriageComplaint').mockResolvedValue({
      auto_filled: true,
      title: 'No water supply at residence',
      category_id: 'C004',
      category: 'Water Supply',
      subcategory: 'Irregular water supply',
      department_code: 'D002',
      department_name: 'Water Supply Department',
      priority: 'HIGH',
      confidence: 0.92,
      needs_manual_input: false,
      fallback_reason: null,
    })

    render(
      <CitizenAssistant
        token="tok"
        userEmail="cit@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    fireEvent.change(textarea, { target: { value: 'Mere ghar mein paani nahi' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })
    expect(spy).not.toHaveBeenCalled()

    fireEvent.change(textarea, { target: { value: 'Mere ghar mein paani nahi aa raha.' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })

    expect(spy).toHaveBeenCalledTimes(1)
    expect(spy).toHaveBeenCalledWith('tok', 'Mere ghar mein paani nahi aa raha.', 'en')
    const summaryCard = screen.getByRole('region', { name: 'AI Triage Summary' })
    expect(summaryCard).toBeInTheDocument()
    expect(summaryCard).toHaveTextContent('No water supply at residence')
    expect(summaryCard).toHaveTextContent('92%')

    // Edit reveals manual fields without clearing complaint
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    expect(screen.getByLabelText('Short title')).toHaveValue('No water supply at residence')

    // Continue navigates directly to Step 2 (Location)
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Where is it?')).toBeInTheDocument()
  })

  it('falls back to manual fields and shows Retry button when AI triage returns low confidence', async () => {
    vi.spyOn(intakeClient, 'autoTriageComplaint').mockResolvedValue({
      auto_filled: false,
      title: null,
      category_id: null,
      category: null,
      subcategory: null,
      department_code: null,
      department_name: null,
      priority: null,
      confidence: 0.41,
      needs_manual_input: true,
      fallback_reason: 'low_confidence',
    })

    render(
      <CitizenAssistant
        token="tok"
        userEmail="cit@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    fireEvent.change(textarea, { target: { value: 'Something is broken near my house.' } })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })

    expect(screen.queryByRole('region', { name: 'AI Triage Summary' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Short title')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry AI auto-fill' })).toBeInTheDocument()
    expect(textarea).toHaveValue('Something is broken near my house.')
  })

  it('ignores stale responses when complaint text changes before earlier request resolves', async () => {
    let resolveA!: (val: intakeClient.AutoTriageResponse) => void
    let resolveB!: (val: intakeClient.AutoTriageResponse) => void
    const promiseA = new Promise<intakeClient.AutoTriageResponse>((r) => {
      resolveA = r
    })
    const promiseB = new Promise<intakeClient.AutoTriageResponse>((r) => {
      resolveB = r
    })

    const spy = vi
      .spyOn(intakeClient, 'autoTriageComplaint')
      .mockReturnValueOnce(promiseA)
      .mockReturnValueOnce(promiseB)

    render(
      <CitizenAssistant
        token="tok"
        userEmail="cit-stale@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    fireEvent.change(textarea, { target: { value: 'Complaint A about street water pipe leak' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })
    expect(spy).toHaveBeenCalledTimes(1)

    // Change to Complaint B before A resolves
    fireEvent.change(textarea, { target: { value: 'Complaint B about broken transformer pole' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })
    expect(spy).toHaveBeenCalledTimes(2)

    // Resolve stale A first -> must NOT render A's title
    await act(async () => {
      resolveA({
        auto_filled: true,
        title: 'Stale Title A',
        category_id: 'C004',
        category: 'Water Supply',
        subcategory: 'Leak',
        department_code: 'D002',
        department_name: 'Water Supply Department',
        priority: 'HIGH',
        confidence: 0.9,
        needs_manual_input: false,
        fallback_reason: null,
      })
      await Promise.resolve()
    })
    expect(screen.queryByText(/Stale Title A/)).not.toBeInTheDocument()

    // Resolve current B -> B's AI Summary Card renders
    await act(async () => {
      resolveB({
        auto_filled: true,
        title: 'Broken transformer pole B',
        category_id: 'C004',
        category: 'Water Supply',
        subcategory: 'Irregular water supply',
        department_code: 'D002',
        department_name: 'Water Supply Department',
        priority: 'CRITICAL',
        confidence: 0.94,
        needs_manual_input: false,
        fallback_reason: null,
      })
      await Promise.resolve()
    })
    const summaryCard = screen.getByRole('region', { name: 'AI Triage Summary' })
    expect(summaryCard).toHaveTextContent('Broken transformer pole B')
    expect(summaryCard).not.toHaveTextContent('Stale Title A')
  })

  it('suppresses duplicate calls on unchanged text or title edits and supports manual retry failure', async () => {
    const spy = vi
      .spyOn(intakeClient, 'autoTriageComplaint')
      .mockRejectedValueOnce(new Error('Network timeout'))
      .mockRejectedValueOnce(new Error('Still down'))

    render(
      <CitizenAssistant
        token="tok"
        userEmail="cit-retry@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    fireEvent.change(textarea, { target: { value: 'Mere ghar mein paani nahi aa raha.' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })
    expect(spy).toHaveBeenCalledTimes(1)

    // Editing manual short title does not retrigger auto-triage
    const titleInput = screen.getByLabelText('Short title')
    fireEvent.change(titleInput, { target: { value: 'Manual water title' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(spy).toHaveBeenCalledTimes(1)

    // Explicit retry triggers another call and keeps manual entry usable on failure
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Retry AI auto-fill' }))
      await Promise.resolve()
    })
    expect(spy).toHaveBeenCalledTimes(2)
    expect(screen.getByLabelText('Short title')).toHaveValue('Manual water title')
  })

  it('enforces 15 trimmed-character minimum threshold before triggering triage', async () => {
    const spy = vi.spyOn(intakeClient, 'autoTriageComplaint').mockResolvedValue({
      auto_filled: true,
      title: 'Threshold met title',
      category_id: 'C004',
      category: 'Water Supply',
      subcategory: 'Irregular water supply',
      department_code: 'D002',
      department_name: 'Water Supply Department',
      priority: 'MEDIUM',
      confidence: 0.85,
      needs_manual_input: false,
      fallback_reason: null,
    })

    render(
      <CitizenAssistant
        token="tok"
        userEmail="cit-min@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    // 14 trimmed characters + padding spaces -> must NOT trigger
    fireEvent.change(textarea, { target: { value: '   12345678901234   ' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(spy).not.toHaveBeenCalled()

    // Exactly 15 trimmed characters -> triggers once after debounce
    fireEvent.change(textarea, { target: { value: '123456789012345' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(850)
    })
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('cancels pending debounce and ignores late response after unmount', async () => {
    const spy = vi.spyOn(intakeClient, 'autoTriageComplaint')
    const { unmount } = render(
      <CitizenAssistant
        token="tok"
        userEmail="cit-unmount@test.local"
        userName="Citizen"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
        onOpen={() => {}}
      />,
    )

    const textarea = screen.getByLabelText('Describe the problem, or tap the mic and speak')
    fireEvent.change(textarea, { target: { value: 'Mere ghar mein paani nahi aa raha.' } })
    unmount()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(spy).not.toHaveBeenCalled()
  })
})
