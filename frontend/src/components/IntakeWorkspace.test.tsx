import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { fetchCategories } from '../api/intakeClient.ts'
import type { CategoryOption } from '../types/intake.ts'
import App from '../App.tsx'
import { IntakeWorkspace } from './IntakeWorkspace.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_LANGUAGES = {
  speech_provider: 'mock',
  items: [
    { language_code: 'mr', language_name: 'Marathi', native_label: 'मराठी (Marathi)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'hi', language_name: 'Hindi', native_label: 'हिन्दी (Hindi)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'en', language_name: 'English', native_label: 'English', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'kn', language_name: 'Kannada', native_label: 'ಕನ್ನಡ (Kannada)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'te', language_name: 'Telugu', native_label: 'తెలుగు (Telugu)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'bho', language_name: 'Bhojpuri', native_label: 'भोजपुरी (Bhojpuri)', text_understanding_supported: true, speech_recognition_status: 'UNSUPPORTED', notes: 'Bhojpuri speech recognition is not officially supported; edit transcript manually.' },
    { language_code: 'gu', language_name: 'Gujarati', native_label: 'ગુજરાતી (Gujarati)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'bn', language_name: 'Bengali', native_label: 'বাংলা (Bengali)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'ta', language_name: 'Tamil', native_label: 'தமிழ் (Tamil)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
    { language_code: 'fr', language_name: 'French', native_label: 'Français (French)', text_understanding_supported: true, speech_recognition_status: 'DOCUMENTED', notes: 'Supported.' },
  ],
}

const SAMPLE_CATEGORIES: {
  items: CategoryOption[]
  total: number
  limit: number
  offset: number
} = {
  items: [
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
  ],
  total: 1,
  limit: 100,
  offset: 0,
}

describe('Phase 4.2 Citizen Conversational Intake UI', () => {
  it('supports login, language capability inspection, text multi-turn follow-up, draft editing, and explicit confirmation gate', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'

      if (url === '/api/v1/auth/login' && method === 'POST') {
        return jsonResponse({
          access_token: 'jwt-test-token',
          token_type: 'bearer',
          expires_in: 1800,
          user: {
            user_id: 'u-1',
            email: 'citizen@example.org',
            full_name: 'Asha',
            role: 'CITIZEN',
            is_active: true,
          },
        })
      }
      if (url === '/api/v1/intake/languages') {
        return jsonResponse(SAMPLE_LANGUAGES)
      }
      if (url.startsWith('/api/v1/categories')) {
        return jsonResponse(SAMPLE_CATEGORIES)
      }
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-1',
            status: 'ACTIVE',
            turn_count: 2,
            candidate_category_id: 'C004',
            candidate_category_name: 'Water Supply',
            candidate_subcategory: 'Irregular water supply',
            candidate_department_name: 'Water Supply Department',
            candidate_requires_human_review: false,
            title: 'No water supply in village',
            complaint_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
            original_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
            transcript_text: null,
            detected_language: 'mr',
            language_confidence: 0.94,
            language_uncertainty_reason: null,
            citizen_confirmed_language: 'mr',
            broad_location_taluka: null,
            broad_location_locality: null,
            location_district: null,
            location_state: null,
            location_uncertainty_note: 'Taluka missing',
            suggested_urgency: 'MEDIUM',
            urgency_evidence: 'Two-month interruption mentioned.',
            extraction_confidence: 0.85,
            missing_details: ['Which taluka and locality?'],
            clarification_questions: ['Which taluka and locality?'],
            uncertainties: [],
            ready_for_confirmation: false,
            submitted_grievance_id: null,
            created_at: '2026-12-13T10:00:00Z',
            updated_at: '2026-12-13T10:00:00Z',
            confirmed_at: null,
            turns: [
              {
                turn_id: 't-1',
                turn_index: 1,
                role: 'CITIZEN',
                input_modality: 'TEXT',
                message_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
                transcript_text: null,
                detected_language: 'mr',
                audio_mime_type: null,
                audio_duration_seconds: null,
                speech_provider: null,
                created_at: '2026-12-13T10:00:00Z',
              },
              {
                turn_id: 't-2',
                turn_index: 2,
                role: 'ASSISTANT',
                input_modality: 'TEXT',
                message_text: 'कृपया तुमचा तालुका आणि गावाचे नाव सांगा.',
                transcript_text: null,
                detected_language: 'mr',
                audio_mime_type: null,
                audio_duration_seconds: null,
                speech_provider: null,
                created_at: '2026-12-13T10:00:00Z',
              },
            ],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-1/turns' && method === 'POST') {
        return jsonResponse({
          draft_id: 'd-1',
          status: 'READY_FOR_REVIEW',
          turn_count: 4,
          candidate_category_id: 'C004',
          candidate_category_name: 'Water Supply',
          candidate_subcategory: 'Irregular water supply',
          candidate_department_name: 'Water Supply Department',
          candidate_requires_human_review: false,
          title: 'Two-month water outage in Shirpur',
          complaint_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही. शिरपूर, तालुका देगलूर.',
          original_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
          transcript_text: null,
          detected_language: 'mr',
          language_confidence: 0.96,
          language_uncertainty_reason: null,
          citizen_confirmed_language: 'mr',
          broad_location_taluka: 'Degloor',
          broad_location_locality: 'Shirpur',
          location_district: null,
          location_state: null,
          location_uncertainty_note: null,
          suggested_urgency: 'MEDIUM',
          urgency_evidence: 'Two-month interruption mentioned.',
          extraction_confidence: 0.92,
          missing_details: [],
          clarification_questions: [],
          uncertainties: [],
          ready_for_confirmation: true,
          submitted_grievance_id: null,
          created_at: '2026-12-13T10:00:00Z',
          updated_at: '2026-12-13T10:01:00Z',
          confirmed_at: null,
          turns: [],
        })
      }
      if (url === '/api/v1/intake/drafts/d-1' && method === 'PATCH') {
        const body = JSON.parse(String(init?.body ?? '{}')) as { broad_location_locality?: string }
        return jsonResponse({
          draft_id: 'd-1',
          status: 'READY_FOR_REVIEW',
          turn_count: 5,
          candidate_category_id: 'C004',
          candidate_category_name: 'Water Supply',
          candidate_subcategory: 'Irregular water supply',
          candidate_department_name: 'Water Supply Department',
          candidate_requires_human_review: false,
          title: 'Two-month water outage in Shirpur',
          complaint_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही. शिरपूर, तालुका देगलूर.',
          original_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
          transcript_text: null,
          detected_language: 'mr',
          language_confidence: 0.96,
          language_uncertainty_reason: null,
          citizen_confirmed_language: 'mr',
          broad_location_taluka: 'Degloor',
          broad_location_locality: body.broad_location_locality ?? 'Shirpur Ward 2',
          location_district: 'Nanded',
          location_state: 'Maharashtra',
          location_uncertainty_note: null,
          suggested_urgency: 'MEDIUM',
          urgency_evidence: 'Two-month interruption mentioned.',
          extraction_confidence: 0.92,
          missing_details: [],
          clarification_questions: [],
          uncertainties: [],
          ready_for_confirmation: true,
          submitted_grievance_id: null,
          created_at: '2026-12-13T10:00:00Z',
          updated_at: '2026-12-13T10:02:00Z',
          confirmed_at: null,
          turns: [],
        })
      }
      if (url === '/api/v1/intake/drafts/d-1/confirm' && method === 'POST') {
        const reqHeaders = init?.headers as Record<string, string>
        expect(reqHeaders['Idempotency-Key']).toBeTruthy()
        return jsonResponse(
          {
            draft: {
              draft_id: 'd-1',
              status: 'CONFIRMED_SUBMITTED',
              turn_count: 5,
              candidate_category_id: 'C004',
              candidate_category_name: 'Water Supply',
              candidate_subcategory: 'Irregular water supply',
              candidate_department_name: 'Water Supply Department',
              candidate_requires_human_review: false,
              title: 'Two-month water outage in Shirpur',
              complaint_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही. शिरपूर, तालुका देगलूर.',
              original_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.',
              transcript_text: null,
              detected_language: 'mr',
              language_confidence: 0.96,
              language_uncertainty_reason: null,
              citizen_confirmed_language: 'mr',
              broad_location_taluka: 'Degloor',
              broad_location_locality: 'Shirpur Ward 2',
              location_district: 'Nanded',
              location_state: 'Maharashtra',
              location_uncertainty_note: null,
              suggested_urgency: 'MEDIUM',
              urgency_evidence: 'Two-month interruption mentioned.',
              extraction_confidence: 0.92,
              missing_details: [],
              clarification_questions: [],
              uncertainties: [],
              ready_for_confirmation: true,
              submitted_grievance_id: 'grv-final-1',
              created_at: '2026-12-13T10:00:00Z',
              updated_at: '2026-12-13T10:03:00Z',
              confirmed_at: '2026-12-13T10:03:00Z',
              turns: [],
            },
            grievance: {
              grievance_id: 'grv-final-1',
              category_id: 'C004',
              department_id: 'D002',
              policy_category: 'Water Supply',
              policy_subcategory: 'Irregular water supply',
              policy_department_name: 'Water Supply Department',
              policy_sla_days: 5,
              policy_requires_human_review: false,
              title: 'Two-month water outage in Shirpur',
              complaint_text: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही. शिरपूर, तालुका देगलूर.',
              input_language: 'mr',
              broad_location_taluka: 'Degloor',
              broad_location_locality: 'Shirpur Ward 2',
              status: 'SUBMITTED',
              priority: 'MEDIUM',
              created_at: '2026-12-13T10:03:00Z',
            },
            is_idempotent_replay: false,
          },
          201,
        )
      }
      return jsonResponse({ detail: 'Unhandled route' }, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    window.history.replaceState(null, '', '/login')
    try {
      const { unmount } = render(<App />)

      fireEvent.change(screen.getByLabelText(/Email Address/i), {
        target: { value: 'citizen@example.org' },
      })
      fireEvent.change(screen.getByLabelText(/Password/i), {
        target: { value: 'StrongPass!123' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Sign In' }))

      await screen.findByText(/Citizen Grievance Portal/i)
      unmount()

      render(
        <IntakeWorkspace
          token="tok-citizen"
          userEmail="citizen@example.org"
          onSignOut={() => undefined}
        />,
      )

      await screen.findByText(/Citizen Grievance Conversational Intake/i)

      // Check Bhojpuri honesty banner
      const langSelect = screen.getByLabelText('Preferred Input Language')
      fireEvent.change(langSelect, { target: { value: 'bho' } })
      expect(await screen.findByText(/UNSUPPORTED/i)).toBeInTheDocument()

      // Switch to Marathi and submit text draft
      fireEvent.change(langSelect, { target: { value: 'mr' } })
      fireEvent.change(screen.getByLabelText(/Complaint Message/i), {
        target: { value: 'आमच्या गावात दोन महिन्यांपासून पाणी येत नाही.' },
      })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))

      await screen.findByText(/Detected Language: mr/i)
      expect(screen.getByText(/कृपया तुमचा तालुका/)).toBeInTheDocument()

      // Confirmation gate starts disabled cleanly
      const confirmBtn = screen.getByRole('button', { name: /Confirm & Submit Grievance/i })
      expect(confirmBtn).toBeDisabled()

      // Follow-up conversation turn
      fireEvent.change(screen.getByLabelText(/Reply \/ Additional Details/i), {
        target: { value: 'Degloor Shirpur' },
      })
      fireEvent.click(screen.getByRole('button', { name: /Send Follow-Up/i }))
      await waitFor(() =>
        expect((screen.getByLabelText(/Taluka/i) as HTMLInputElement).value).toBe('Degloor'),
      )

      // Edit locality and save
      fireEvent.change(screen.getByLabelText(/Village \/ Locality/i), {
        target: { value: 'Shirpur Ward 2' },
      })
      fireEvent.click(screen.getByRole('button', { name: /Save Draft Changes/i }))
      await screen.findByText(/Draft changes saved cleanly/i)

      // Check explicit confirmation checkbox and submit
      fireEvent.click(screen.getByRole('checkbox'))
      expect(confirmBtn).toBeEnabled()
      fireEvent.click(confirmBtn)

      await screen.findByText(/Submitted Grievance Receipt/i)
      expect(screen.getByText('grv-final-1')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('automatically persists unsaved edits in exact PATCH-then-confirm order using returned draft', async () => {
    const callSequence: string[] = []
    let capturedPatchBody: Record<string, unknown> | null = null

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(SAMPLE_CATEGORIES)
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-dirty-1',
            status: 'ACTIVE',
            turn_count: 1,
            candidate_category_id: 'C004',
            candidate_category_name: 'Water Supply',
            candidate_subcategory: 'Irregular water supply',
            candidate_department_name: 'Water Supply Department',
            candidate_requires_human_review: false,
            title: 'Initial water issue',
            complaint_text: 'Original description before edits.',
            original_text: 'Original description before edits.',
            transcript_text: null,
            detected_language: 'en',
            language_confidence: 0.96,
            language_uncertainty_reason: null,
            citizen_confirmed_language: 'en',
            broad_location_taluka: 'Nanded',
            broad_location_locality: 'Old Locality',
            location_district: 'Nanded',
            location_state: 'Maharashtra',
            location_uncertainty_note: null,
            suggested_urgency: 'MEDIUM',
            urgency_evidence: null,
            extraction_confidence: 0.9,
            missing_details: [],
            clarification_questions: [],
            uncertainties: [],
            ready_for_confirmation: true,
            submitted_grievance_id: null,
            created_at: '2026-12-13T10:00:00Z',
            updated_at: '2026-12-13T10:00:00Z',
            confirmed_at: null,
            turns: [],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-dirty-1' && method === 'PATCH') {
        callSequence.push('PATCH')
        capturedPatchBody = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>
        return jsonResponse({
          draft_id: 'd-dirty-1',
          status: 'READY_FOR_REVIEW',
          turn_count: 1,
          candidate_category_id: 'C004',
          candidate_category_name: 'Water Supply',
          candidate_subcategory: 'Irregular water supply',
          candidate_department_name: 'Water Supply Department',
          candidate_requires_human_review: false,
          title: 'Server normalized title',
          complaint_text: 'Updated complaint details saved cleanly before confirm.',
          original_text: 'Original description before edits.',
          transcript_text: null,
          detected_language: 'en',
          language_confidence: 0.96,
          language_uncertainty_reason: null,
          citizen_confirmed_language: 'en',
          broad_location_taluka: 'Degloor',
          broad_location_locality: 'Ward 9',
          location_district: 'Nanded',
          location_state: 'Maharashtra',
          location_uncertainty_note: null,
          suggested_urgency: 'MEDIUM',
          urgency_evidence: null,
          extraction_confidence: 0.9,
          missing_details: [],
          clarification_questions: [],
          uncertainties: [],
          ready_for_confirmation: true,
          submitted_grievance_id: null,
          created_at: '2026-12-13T10:00:00Z',
          updated_at: '2026-12-13T10:01:00Z',
          confirmed_at: null,
          turns: [],
        })
      }
      if (url === '/api/v1/intake/drafts/d-dirty-1/confirm' && method === 'POST') {
        callSequence.push('CONFIRM')
        return jsonResponse(
          {
            draft: {
              draft_id: 'd-dirty-1',
              status: 'CONFIRMED_SUBMITTED',
              turn_count: 1,
              candidate_category_id: 'C004',
              candidate_category_name: 'Water Supply',
              candidate_subcategory: 'Irregular water supply',
              candidate_department_name: 'Water Supply Department',
              candidate_requires_human_review: false,
              title: 'Server normalized title',
              complaint_text: 'Updated complaint details saved cleanly before confirm.',
              original_text: 'Original description before edits.',
              transcript_text: null,
              detected_language: 'en',
              language_confidence: 0.96,
              language_uncertainty_reason: null,
              citizen_confirmed_language: 'en',
              broad_location_taluka: 'Degloor',
              broad_location_locality: 'Ward 9',
              location_district: 'Nanded',
              location_state: 'Maharashtra',
              location_uncertainty_note: null,
              suggested_urgency: 'MEDIUM',
              urgency_evidence: null,
              extraction_confidence: 0.9,
              missing_details: [],
              clarification_questions: [],
              uncertainties: [],
              ready_for_confirmation: true,
              submitted_grievance_id: 'grv-dirty-1',
              created_at: '2026-12-13T10:00:00Z',
              updated_at: '2026-12-13T10:02:00Z',
              confirmed_at: '2026-12-13T10:02:00Z',
              turns: [],
            },
            grievance: {
              grievance_id: 'grv-dirty-1',
              category_id: 'C004',
              department_id: 'D002',
              policy_department_name: 'Water Supply Department',
              policy_sla_days: 5,
              policy_requires_human_review: false,
              title: 'Server normalized title',
              complaint_text: 'Updated complaint details saved cleanly before confirm.',
              input_language: 'en',
              broad_location_taluka: 'Degloor',
              broad_location_locality: 'Ward 9',
              status: 'SUBMITTED',
              priority: 'MEDIUM',
              created_at: '2026-12-13T10:02:00Z',
            },
            is_idempotent_replay: false,
          },
          201,
        )
      }
      return jsonResponse({}, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<IntakeWorkspace token="tkn" userEmail="test@test.org" onSignOut={() => undefined} />)

      fireEvent.change(screen.getByLabelText(/Complaint Message/i), { target: { value: 'Original complaint' } })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))
      await screen.findByText(/Draft updated/)

      fireEvent.change(screen.getByLabelText(/Title/i), {
        target: { value: '  Edited title locally  ' },
      })
      fireEvent.change(screen.getByLabelText(/Description/i), {
        target: { value: 'Updated complaint details saved cleanly before confirm.' },
      })
      fireEvent.change(screen.getByLabelText(/Taluka/i), { target: { value: 'Degloor' } })
      fireEvent.change(screen.getByLabelText(/Village \/ Locality/i), { target: { value: 'Ward 9' } })

      fireEvent.click(screen.getByRole('checkbox'))
      fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit Grievance/i }))

      await screen.findByText(/Grievance officially confirmed and submitted/)
      expect(callSequence).toEqual(['PATCH', 'CONFIRM'])
      expect(capturedPatchBody).toMatchObject({
        candidate_category_id: 'C004',
        title: 'Edited title locally',
        complaint_text: 'Updated complaint details saved cleanly before confirm.',
        broad_location_taluka: 'Degloor',
        broad_location_locality: 'Ward 9',
      })
      expect((screen.getByLabelText(/Title/i) as HTMLInputElement).value).toBe('Server normalized title')
      expect(screen.getByText('grv-dirty-1')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('aborts confirmation when auto-save PATCH fails, preserves unsaved edits, and allows retry', async () => {
    let confirmCalls = 0
    let patchAttempt = 0

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(SAMPLE_CATEGORIES)
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-fail-1',
            status: 'ACTIVE',
            turn_count: 1,
            candidate_category_id: 'C004',
            title: 'Initial title',
            complaint_text: 'Original description',
            detected_language: 'en',
            citizen_confirmed_language: 'en',
            broad_location_taluka: 'Nanded',
            broad_location_locality: 'Ward 1',
            location_district: null,
            location_state: null,
            turns: [],
            missing_details: [],
            clarification_questions: [],
            uncertainties: [],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-fail-1' && method === 'PATCH') {
        patchAttempt += 1
        if (patchAttempt === 1) {
          return jsonResponse({ detail: 'Validation error saving edited description' }, 422)
        }
        return jsonResponse({
          draft_id: 'd-fail-1',
          status: 'READY_FOR_REVIEW',
          turn_count: 1,
          candidate_category_id: 'C004',
          title: 'Initial title',
          complaint_text: 'Citizen unsaved edit kept intact',
          detected_language: 'en',
          citizen_confirmed_language: 'en',
          broad_location_taluka: 'Nanded',
          broad_location_locality: 'Ward 1',
          location_district: null,
          location_state: null,
          turns: [],
          missing_details: [],
          clarification_questions: [],
          uncertainties: [],
        })
      }
      if (url === '/api/v1/intake/drafts/d-fail-1/confirm' && method === 'POST') {
        confirmCalls += 1
        return jsonResponse(
          {
            draft: {
              draft_id: 'd-fail-1',
              status: 'CONFIRMED_SUBMITTED',
              title: 'Initial title',
              complaint_text: 'Citizen unsaved edit kept intact',
              detected_language: 'en',
              citizen_confirmed_language: 'en',
              broad_location_taluka: 'Nanded',
              broad_location_locality: 'Ward 1',
              turns: [],
              missing_details: [],
              clarification_questions: [],
              uncertainties: [],
            },
            grievance: {
              grievance_id: 'grv-retry-ok',
              category_id: 'C004',
              department_id: 'D002',
              policy_department_name: 'Water Supply Department',
              policy_sla_days: 5,
              policy_requires_human_review: false,
              title: 'Initial title',
              complaint_text: 'Citizen unsaved edit kept intact',
              input_language: 'en',
              broad_location_taluka: 'Nanded',
              broad_location_locality: 'Ward 1',
              status: 'SUBMITTED',
              priority: 'MEDIUM',
              created_at: '2026-12-13T10:02:00Z',
            },
            is_idempotent_replay: false,
          },
          201,
        )
      }
      return jsonResponse({}, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<IntakeWorkspace token="tkn" userEmail="test@test.org" onSignOut={() => undefined} />)

      fireEvent.change(screen.getByLabelText(/Complaint Message/i), { target: { value: 'Original' } })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))
      await screen.findByText(/Draft updated/)

      const descInput = screen.getByLabelText(/Description/i) as HTMLTextAreaElement
      fireEvent.change(descInput, { target: { value: 'Citizen unsaved edit kept intact' } })
      fireEvent.click(screen.getByRole('checkbox'))
      fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit Grievance/i }))

      await screen.findByText(/Validation error saving edited description/)
      expect(confirmCalls).toBe(0)
      expect(descInput.value).toBe('Citizen unsaved edit kept intact')

      // Retry after transient failure without losing edits or confirmation checkbox
      fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit Grievance/i }))
      await screen.findByText(/Grievance officially confirmed and submitted/)
      expect(patchAttempt).toBe(2)
      expect(confirmCalls).toBe(1)
      expect(screen.getByText('grv-retry-ok')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('skips PATCH when form is unchanged including auto-detected language fallback and syncs confirmed UI state', async () => {
    let patchCalls = 0
    let confirmCalls = 0

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(SAMPLE_CATEGORIES)
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-clean-1',
            status: 'READY_FOR_REVIEW',
            turn_count: 1,
            candidate_category_id: 'C004',
            title: 'Initial Hindi complaint',
            complaint_text: 'Original Hindi description',
            transcript_text: null,
            // citizen_confirmed_language intentionally null while detected_language is 'hi'
            // to ensure fallback population does not trigger false dirty PATCH
            detected_language: 'hi',
            citizen_confirmed_language: null,
            broad_location_taluka: 'Nanded',
            broad_location_locality: 'Ward 3',
            location_district: 'Nanded',
            location_state: 'Maharashtra',
            turns: [],
            missing_details: [],
            clarification_questions: [],
            uncertainties: [],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-clean-1' && method === 'PATCH') {
        patchCalls += 1
        return jsonResponse({})
      }
      if (url === '/api/v1/intake/drafts/d-clean-1/confirm' && method === 'POST') {
        confirmCalls += 1
        return jsonResponse(
          {
            draft: {
              draft_id: 'd-clean-1',
              status: 'CONFIRMED_SUBMITTED',
              candidate_category_id: 'C004',
              title: 'Canonical Backend Confirmed Title',
              complaint_text: 'Original Hindi description',
              detected_language: 'hi',
              citizen_confirmed_language: 'hi',
              broad_location_taluka: 'Nanded',
              broad_location_locality: 'Ward 3',
              location_district: 'Nanded',
              location_state: 'Maharashtra',
              submitted_grievance_id: 'grv-clean-1',
              turns: [],
              missing_details: [],
              clarification_questions: [],
              uncertainties: [],
            },
            grievance: {
              grievance_id: 'grv-clean-1',
              category_id: 'C004',
              department_id: 'D002',
              policy_department_name: 'Water Supply Department',
              policy_sla_days: 5,
              policy_requires_human_review: false,
              title: 'Canonical Backend Confirmed Title',
              complaint_text: 'Original Hindi description',
              input_language: 'hi',
              broad_location_taluka: 'Nanded',
              broad_location_locality: 'Ward 3',
              status: 'SUBMITTED',
              priority: 'MEDIUM',
              created_at: '2026-12-13T10:03:00Z',
            },
            is_idempotent_replay: false,
          },
          201,
        )
      }
      return jsonResponse({}, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<IntakeWorkspace token="tkn" userEmail="test@test.org" onSignOut={() => undefined} />)

      fireEvent.change(screen.getByLabelText(/Complaint Message/i), { target: { value: 'Original' } })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))
      await screen.findByText(/Draft updated/)

      fireEvent.click(screen.getByRole('checkbox'))
      fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit Grievance/i }))

      await screen.findByText(/Grievance officially confirmed and submitted/)
      expect(patchCalls).toBe(0)
      expect(confirmCalls).toBe(1)
      // Verify syncDraftToForm updated form fields and preserved Submitted Grievance Receipt
      const titleInput = screen.getByLabelText(/Title/i) as HTMLInputElement
      expect(titleInput.value).toBe('Canonical Backend Confirmed Title')
      expect(titleInput).toBeDisabled()
      expect(screen.getByText(/Submitted Grievance Receipt/i)).toBeInTheDocument()
      expect(screen.getByText('grv-clean-1')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('prevents duplicate PATCH or confirm requests under synchronous rapid double-clicks via ref guard and releases on error', async () => {
    let patchCallCount = 0
    let confirmCallCount = 0
    let rejectFirstPatch: ((reason?: unknown) => void) | null = null
    let resolveConfirm: ((value: Response) => void) | null = null
    let allowSecondRun = false

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(SAMPLE_CATEGORIES)
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-race-1',
            status: 'ACTIVE',
            candidate_category_id: 'C004',
            title: 'Initial',
            complaint_text: 'Original',
            detected_language: 'en',
            citizen_confirmed_language: 'en',
            broad_location_taluka: 'Nanded',
            broad_location_locality: 'Ward 1',
            turns: [],
            missing_details: [],
            clarification_questions: [],
            uncertainties: [],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-race-1' && method === 'PATCH') {
        patchCallCount += 1
        if (!allowSecondRun) {
          return await new Promise<Response>((_resolve, reject) => {
            rejectFirstPatch = reject
          })
        }
        return jsonResponse({
          draft_id: 'd-race-1',
          status: 'READY_FOR_REVIEW',
          candidate_category_id: 'C004',
          title: 'Initial',
          complaint_text: 'Edited twice safe',
          detected_language: 'en',
          citizen_confirmed_language: 'en',
          broad_location_taluka: 'Nanded',
          broad_location_locality: 'Ward 1',
          turns: [],
          missing_details: [],
          clarification_questions: [],
          uncertainties: [],
        })
      }
      if (url === '/api/v1/intake/drafts/d-race-1/confirm' && method === 'POST') {
        confirmCallCount += 1
        return await new Promise<Response>((resolve) => {
          resolveConfirm = resolve
        })
      }
      return jsonResponse({}, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<IntakeWorkspace token="tkn" userEmail="test@test.org" onSignOut={() => undefined} />)

      fireEvent.change(screen.getByLabelText(/Complaint Message/i), { target: { value: 'Original' } })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))
      await screen.findByText(/Draft updated/)

      fireEvent.change(screen.getByLabelText(/Description/i), { target: { value: 'Edited twice safe' } })
      fireEvent.click(screen.getByRole('checkbox'))
      const confirmBtn = screen.getByRole('button', { name: /Confirm & Submit Grievance/i })

      // Rapid synchronous clicks before React re-render while PATCH promise is pending
      fireEvent.click(confirmBtn)
      fireEvent.click(confirmBtn)
      fireEvent.click(confirmBtn)

      await waitFor(() => expect(patchCallCount).toBe(1))
      expect(confirmCallCount).toBe(0)

      // Fail first PATCH and verify guard releases cleanly so subsequent clicks succeed
      rejectFirstPatch?.(new Error('Network glitch during auto-save'))
      await screen.findByText(/Network glitch during auto-save/)

      allowSecondRun = true
      fireEvent.click(confirmBtn)
      fireEvent.click(confirmBtn)

      await waitFor(() => expect(confirmCallCount).toBe(1))
      expect(patchCallCount).toBe(2)

      resolveConfirm?.(
        jsonResponse(
          {
            draft: {
              draft_id: 'd-race-1',
              status: 'CONFIRMED_SUBMITTED',
              candidate_category_id: 'C004',
              title: 'Initial',
              complaint_text: 'Edited twice safe',
              detected_language: 'en',
              citizen_confirmed_language: 'en',
              broad_location_taluka: 'Nanded',
              broad_location_locality: 'Ward 1',
              turns: [],
              missing_details: [],
              clarification_questions: [],
              uncertainties: [],
            },
            grievance: {
              grievance_id: 'grv-race-1',
              policy_department_name: 'Water Supply Department',
              policy_requires_human_review: false,
              input_language: 'en',
              status: 'SUBMITTED',
            },
            is_idempotent_replay: false,
          },
          201,
        ),
      )

      await screen.findByText(/Grievance officially confirmed and submitted/)
      expect(patchCallCount).toBe(2)
      expect(confirmCallCount).toBe(1)
    } finally {
      vi.unstubAllGlobals()
    }
  })


  it('supports voice upload, transcript correction, and surfaces backend voice errors cleanly', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(SAMPLE_CATEGORIES)
      if (url === '/api/v1/intake/drafts/voice' && method === 'POST') {
        const bodyForm = init?.body as FormData
        const uploaded = bodyForm.get('audio_file') as File
        if (uploaded.name === 'bad.txt') {
          return jsonResponse({ detail: 'Unsupported or unrecognized audio binary content.' }, 422)
        }
        return jsonResponse(
          {
            draft_id: 'd-voice-1',
            status: 'ACTIVE',
            turn_count: 2,
            candidate_category_id: 'C004',
            candidate_category_name: 'Water Supply',
            candidate_subcategory: 'Irregular water supply',
            candidate_department_name: 'Water Supply Department',
            candidate_requires_human_review: false,
            title: 'Voice complaint water supply',
            complaint_text: 'Hamare area mein paani nahi aa raha',
            original_text: 'Hamare area mein paani nahi aa raha',
            transcript_text: 'Hamare area mein paani nahi aa raha',
            detected_language: 'hi',
            language_confidence: 0.89,
            language_uncertainty_reason: null,
            citizen_confirmed_language: null,
            broad_location_taluka: null,
            broad_location_locality: null,
            location_district: null,
            location_state: null,
            location_uncertainty_note: null,
            suggested_urgency: 'MEDIUM',
            urgency_evidence: null,
            extraction_confidence: 0.8,
            missing_details: ['Taluka'],
            clarification_questions: [],
            uncertainties: [],
            ready_for_confirmation: false,
            submitted_grievance_id: null,
            created_at: '2026-12-13T10:00:00Z',
            updated_at: '2026-12-13T10:00:00Z',
            confirmed_at: null,
            turns: [],
          },
          201,
        )
      }
      if (url === '/api/v1/intake/drafts/d-voice-1' && method === 'PATCH') {
        const body = JSON.parse(String(init?.body ?? '{}')) as { transcript_text?: string }
        return jsonResponse({
          draft_id: 'd-voice-1',
          status: 'ACTIVE',
          turn_count: 3,
          candidate_category_id: 'C004',
          candidate_category_name: 'Water Supply',
          candidate_subcategory: 'Irregular water supply',
          candidate_department_name: 'Water Supply Department',
          candidate_requires_human_review: false,
          title: 'Voice complaint water supply',
          complaint_text: 'Hamare area mein paani nahi aa raha',
          original_text: 'Hamare area mein paani nahi aa raha',
          transcript_text: body.transcript_text ?? 'Corrected transcript',
          detected_language: 'hi',
          language_confidence: 0.89,
          language_uncertainty_reason: null,
          citizen_confirmed_language: 'hi',
          broad_location_taluka: null,
          broad_location_locality: null,
          location_district: null,
          location_state: null,
          location_uncertainty_note: null,
          suggested_urgency: 'MEDIUM',
          urgency_evidence: null,
          extraction_confidence: 0.8,
          missing_details: ['Taluka'],
          clarification_questions: [],
          uncertainties: [],
          ready_for_confirmation: false,
          submitted_grievance_id: null,
          created_at: '2026-12-13T10:00:00Z',
          updated_at: '2026-12-13T10:01:00Z',
          confirmed_at: null,
          turns: [],
        })
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      render(<IntakeWorkspace token="tkn" userEmail="voice@example.org" onSignOut={() => undefined} />)

      const fileInput = screen.getByLabelText(/Upload audio recording/i) as HTMLInputElement

      // Invalid audio upload displays backend error cleanly
      const badFile = new File(['bad text'], 'bad.txt', { type: 'text/plain' })
      fireEvent.change(fileInput, { target: { files: [badFile] } })
      await screen.findByText(/Unsupported or unrecognized audio binary content/i)

      // Valid WAV upload generates draft with editable transcript
      const wavFile = new File([new Uint8Array([82, 73, 70, 70])], 'voice.wav', { type: 'audio/wav' })
      fireEvent.change(fileInput, { target: { files: [wavFile] } })
      const transcriptBox = await screen.findByLabelText(/Voice Transcript/i)
      expect((transcriptBox as HTMLTextAreaElement).value).toBe('Hamare area mein paani nahi aa raha')

      fireEvent.change(transcriptBox, {
        target: { value: 'Hamare area Sector 4 mein 3 din se paani nahi aa raha' },
      })
      fireEvent.click(screen.getByRole('button', { name: /Save Draft Changes/i }))
      await screen.findByText(/Draft changes saved cleanly/i)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('aligns fetchCategories and IntakeWorkspace category selector with backend CategoryCitizenResponse fields', async () => {
    const backendCategoriesPayload = {
      items: [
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
        {
          category_id: 'C021',
          category: 'Women & Child Safety',
          subcategory: 'Harassment complaint',
          responsible_department_id: 'D011',
          responsible_department: 'Women and Child Welfare Department',
          sla_days: 2,
          default_priority: 'CRITICAL',
          requires_human_review: true,
        },
      ],
      total: 2,
      limit: 100,
      offset: 0,
    }

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/intake/languages') return jsonResponse(SAMPLE_LANGUAGES)
      if (url.startsWith('/api/v1/categories')) return jsonResponse(backendCategoriesPayload)
      if (url === '/api/v1/intake/drafts' && method === 'POST') {
        return jsonResponse(
          {
            draft_id: 'd-cat-1',
            status: 'ACTIVE',
            candidate_category_id: 'C004',
            title: 'Water outage report',
            complaint_text: 'No drinking water in ward.',
            detected_language: 'en',
            citizen_confirmed_language: 'en',
            broad_location_taluka: 'Nanded',
            broad_location_locality: 'Ward 5',
            turns: [],
            missing_details: [],
            clarification_questions: [],
            uncertainties: [],
          },
          201,
        )
      }
      return jsonResponse({}, 404)
    })

    vi.stubGlobal('fetch', fetchMock)
    try {
      const loadedCategories: CategoryOption[] = await fetchCategories('tkn')
      expect(loadedCategories).toHaveLength(2)
      expect(loadedCategories[0].responsible_department).toBe('Water Supply Department')
      expect(loadedCategories[0].default_priority).toBe('MEDIUM')
      expect(loadedCategories[1].responsible_department).toBe('Women and Child Welfare Department')
      expect(loadedCategories[1].default_priority).toBe('CRITICAL')
      expect(loadedCategories[1].requires_human_review).toBe(true)

      render(<IntakeWorkspace token="tkn" userEmail="cat@example.org" onSignOut={() => undefined} />)

      fireEvent.change(screen.getByLabelText(/Complaint Message/i), {
        target: { value: 'Water outage report' },
      })
      fireEvent.click(screen.getByRole('button', { name: /Analyze & Create Draft/i }))
      await screen.findByText(/Draft updated/)

      const categorySelect = screen.getByLabelText(/Draft Category/i) as HTMLSelectElement
      await waitFor(() =>
        expect(screen.getByRole('option', { name: /C021 — Women & Child Safety/i })).toBeInTheDocument(),
      )
      fireEvent.change(categorySelect, { target: { value: 'C021' } })
      expect(categorySelect.value).toBe('C021')
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
