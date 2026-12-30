import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as intakeClient from '../../api/intakeClient.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'

vi.mock('leaflet', () => {
  const mapInstance = {
    setView: () => mapInstance,
    flyTo: () => mapInstance,
    once: () => mapInstance,
    off: () => mapInstance,
    on: () => mapInstance,
    panTo: () => mapInstance,
    getZoom: () => 15,
    remove: () => {},
  }
  return {
    default: {
      map: () => mapInstance,
      tileLayer: () => ({ addTo: () => ({}) }),
      marker: () => ({ addTo: () => ({ setLatLng: () => ({}) }), on: () => ({}), remove: () => {} }),
      divIcon: () => ({}),
    },
  }
})

describe('CitizenAssistant Phase 3 Secure Image Upload', () => {
  const revokeSpy = vi.fn()
  const createUrlSpy = vi.fn((f: Blob) => `blob:preview-${(f as File).name ?? 'file'}`)

  beforeEach(() => {
    localStorage.clear()
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createUrlSpy,
      revokeObjectURL: revokeSpy,
    })
    vi.spyOn(intakeClient, 'fetchCategories').mockResolvedValue([
      {
        category_id: 'C001',
        category: 'Roads & Footpaths',
        subcategory: 'Potholes',
        responsible_department: 'Public Works',
        sla_days: 7,
      },
    ])
    vi.spyOn(intakeClient, 'autoTriageComplaint').mockResolvedValue({
      auto_filled: false,
      title: null,
      category_id: null,
      category: null,
      subcategory: null,
      department_code: null,
      department_name: null,
      priority: null,
      confidence: 0,
      needs_manual_input: true,
      fallback_reason: 'low_confidence',
    })
    vi.spyOn(intakeClient, 'analyzeIntakeImages').mockResolvedValue({
      items: [],
      overall_provenance_risk: 'LOW',
      advisory_note: 'Advisory',
    })
    vi.spyOn(intakeClient, 'createTextIntakeDraft').mockResolvedValue({
      draft_id: 'draft-img-1',
      status: 'ACTIVE',
      turn_count: 1,
      candidate_category_id: 'C001',
      candidate_category_name: 'Roads & Footpaths',
      candidate_subcategory: 'Potholes',
      candidate_department_name: 'Public Works',
      candidate_requires_human_review: false,
      title: 'Broken road near school',
      complaint_text: 'Large pothole outside school gate causing traffic.',
      original_text: 'Large pothole outside school gate causing traffic.',
      transcript_text: null,
      detected_language: 'en',
      language_confidence: 0.9,
      language_uncertainty_reason: null,
      citizen_confirmed_language: 'en',
      broad_location_taluka: 'Nanded',
      broad_location_locality: 'Shivajinagar',
      location_district: null,
      location_state: null,
      location_uncertainty_note: null,
      suggested_urgency: 'HIGH',
      urgency_evidence: null,
      extraction_confidence: 0.9,
      missing_details: [],
      clarification_questions: [],
      uncertainties: [],
      ready_for_confirmation: true,
      submitted_grievance_id: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      confirmed_at: null,
      turns: [],
    })
    vi.spyOn(intakeClient, 'patchIntakeDraft').mockImplementation(async (_t, id) => ({
      draft_id: id,
      status: 'READY_FOR_REVIEW',
      turn_count: 1,
      candidate_category_id: 'C001',
      candidate_category_name: 'Roads & Footpaths',
      candidate_subcategory: 'Potholes',
      candidate_department_name: 'Public Works',
      candidate_requires_human_review: false,
      title: 'Broken road near school',
      complaint_text: 'Large pothole outside school gate causing traffic.',
      original_text: 'Large pothole outside school gate causing traffic.',
      transcript_text: null,
      detected_language: 'en',
      language_confidence: 0.9,
      language_uncertainty_reason: null,
      citizen_confirmed_language: 'en',
      broad_location_taluka: 'Nanded',
      broad_location_locality: 'Shivajinagar',
      location_district: null,
      location_state: null,
      location_uncertainty_note: null,
      suggested_urgency: 'HIGH',
      urgency_evidence: null,
      extraction_confidence: 0.9,
      missing_details: [],
      clarification_questions: [],
      uncertainties: [],
      ready_for_confirmation: true,
      submitted_grievance_id: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      confirmed_at: null,
      turns: [],
    }))
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('previews valid images, rejects invalid/oversized files, preserves across steps, and supports removal', async () => {
    render(
      <CitizenAssistant
        token="tok"
        lang="en"
        grievances={[]}
        onSubmitted={() => {}}
      />,
    )

    const input = document.getElementById('citizen-evidence-upload') as HTMLInputElement
    const validPng = new File([new Uint8Array([137, 80, 78, 71])], 'pothole.png', {
      type: 'image/png',
    })
    const badSvg = new File(['<svg></svg>'], 'bad.svg', { type: 'image/svg+xml' })
    const emptyJpg = new File([], 'empty.jpg', { type: 'image/jpeg' })

    fireEvent.change(input, { target: { files: [validPng, badSvg, emptyJpg] } })

    expect(await screen.findByAltText('Preview of pothole.png')).toHaveAttribute(
      'src',
      'blob:preview-pothole.png',
    )
    expect(screen.getByRole('alert')).toHaveTextContent('only JPEG, PNG, or WebP')
    expect(screen.getByRole('alert')).toHaveTextContent('empty files cannot be uploaded')

    // Navigate to Step 2 and back to Step 1: image remains attached
    fireEvent.change(screen.getByPlaceholderText(/Describe the problem/i), {
      target: { value: 'Large pothole outside school gate causing traffic.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('2. Location & Details')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Back/i }))
    expect(screen.getByAltText('Preview of pothole.png')).toBeInTheDocument()

    // Remove preview
    fireEvent.click(screen.getByRole('button', { name: 'Remove pothole.png' }))
    expect(screen.queryByAltText('Preview of pothole.png')).not.toBeInTheDocument()
    expect(revokeSpy).toHaveBeenCalledWith('blob:preview-pothole.png')
  })

  it('retries failed evidence upload without re-submitting the confirmed grievance', async () => {
    vi.useFakeTimers()
    const onSubmitted = vi.fn()
    vi.spyOn(intakeClient, 'autoTriageComplaint').mockResolvedValue({
      auto_filled: true,
      title: 'Broken road near school',
      category_id: 'C001',
      category: 'Roads & Footpaths',
      subcategory: 'Potholes',
      department_code: 'D001',
      department_name: 'Public Works',
      priority: 'HIGH',
      confidence: 0.92,
      needs_manual_input: false,
      fallback_reason: null,
    })
    const confirmSpy = vi.spyOn(intakeClient, 'confirmIntakeDraft').mockResolvedValue({
      draft: {} as never,
      grievance: { grievance_id: 'grv-img-1' } as never,
      is_idempotent_replay: false,
    })
    const uploadSpy = vi
      .spyOn(intakeClient, 'uploadCitizenEvidence')
      .mockRejectedValueOnce(new Error('Network timeout during photo upload'))
      .mockResolvedValueOnce({
        grievance_id: 'grv-img-1',
        uploaded_count: 1,
        items: [],
      })

    render(
      <CitizenAssistant
        token="tok"
        lang="en"
        grievances={[]}
        onSubmitted={onSubmitted}
      />,
    )

    fireEvent.change(screen.getByPlaceholderText(/Describe the problem/i), {
      target: { value: 'Large pothole outside school gate causing traffic.' },
    })
    const input = document.getElementById('citizen-evidence-upload') as HTMLInputElement
    const validJpg = new File([new Uint8Array([255, 216, 255])], 'road.jpg', {
      type: 'image/jpeg',
    })
    fireEvent.change(input, { target: { files: [validJpg] } })

    // Advance past 800ms debounce so AI auto-triage populates category + title
    await act(async () => {
      await vi.advanceTimersByTimeAsync(900)
      await Promise.resolve()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    // Fill required Step 2 manual fields
    fireEvent.change(screen.getByLabelText(/Street or road/i), {
      target: { value: 'Station Road' },
    })
    fireEvent.change(screen.getByLabelText(/Area or locality/i), {
      target: { value: 'Shivajinagar' },
    })
    fireEvent.change(screen.getByLabelText(/Taluka or tehsil/i), {
      target: { value: 'Nanded' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))

    // Step 3: confirm checkbox and submit
    fireEvent.click(screen.getByRole('checkbox'))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Confirm & Submit' }))
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(screen.getByRole('alert')).toHaveTextContent('Network timeout during photo upload')
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(onSubmitted).not.toHaveBeenCalled()

    // Retry photo upload: should NOT call confirmIntakeDraft again
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Retry photo upload' }))
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(onSubmitted).toHaveBeenCalledWith({ grievance_id: 'grv-img-1' })
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(uploadSpy).toHaveBeenCalledTimes(2)
  })
})
