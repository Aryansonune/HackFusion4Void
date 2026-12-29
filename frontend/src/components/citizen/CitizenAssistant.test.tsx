import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { analyzeIntakeImages, createTextIntakeDraft, uploadCitizenEvidence } from '../../api/intakeClient.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'

vi.mock('../../api/intakeClient.ts', () => ({
  fetchCategories: vi.fn(() => Promise.resolve([])),
  fetchIntakeDraft: vi.fn(() => Promise.reject(new Error('not found'))),
  createTextIntakeDraft: vi.fn(() => new Promise(() => {})),
  patchIntakeDraft: vi.fn(),
  confirmIntakeDraft: vi.fn(),
  uploadVoiceIntake: vi.fn(),
  analyzeIntakeImages: vi.fn(),
  uploadCitizenEvidence: vi.fn(() => Promise.resolve({ grievance_id: 'g1', uploaded_count: 1, items: [] })),
}))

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

afterEach(() => {
  cleanup()
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

function open() {
  render(
    <CitizenAssistant
      token="t"
      preset=""
      userEmail="a@b.c"
      userName="A"
      lang="en"
      grievances={[]}
      onOpen={() => {}}
      onSubmitted={() => {}}
    />,
  )
  fireEvent.change(screen.getAllByRole('textbox')[0], {
    target: { value: 'Water pipe is leaking near the gate' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
}

test('Continue does not wait for the server and sends one request', () => {
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(screen.getByText('A few details')).toBeTruthy()
  expect(createTextIntakeDraft).toHaveBeenCalledTimes(1)
})

test('fills only the address parts the geocoder returns', async () => {
  vi.stubGlobal('navigator', {
    geolocation: {
      getCurrentPosition: (ok: (p: unknown) => void) =>
        ok({ coords: { latitude: 1, longitude: 2 } }),
    },
  })
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      json: async () => ({
        display_name: 'Test Road, Testpur',
        address: { road: 'Test Road', postcode: '000000' },
      }),
    })),
  )
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Use My Location' }))
  await screen.findByRole('button', { name: 'Continue with This Location' })
  expect((screen.getByLabelText('PIN code') as HTMLInputElement).value).toBe('000000')
  expect((screen.getByLabelText(/^District/i) as HTMLInputElement).value).toBe('')
})

test('permission denial keeps manual entry available', () => {
  vi.stubGlobal('navigator', {
    geolocation: {
      getCurrentPosition: (_: unknown, no: (e: unknown) => void) => no({ code: 1 }),
    },
  })
  open()
  fireEvent.click(screen.getByRole('button', { name: 'Use My Location' }))
  expect(screen.getByText(/permission was denied/)).toBeTruthy()
  expect(screen.getByText('Enter Address Manually')).toBeTruthy()
})

test('multi-image evidence upload shows provenance signals and inconclusive advisory safely', async () => {
  vi.mocked(analyzeIntakeImages).mockResolvedValueOnce({
    analyzed_count: 2,
    overall_provenance_risk: 'MEDIUM',
    advisory_note:
      'Image authenticity and provenance assessment is probabilistic and may be inconclusive. No complaint is ever rejected automatically based on image signals; an officer will review all evidence.',
    items: [
      {
        filename: 'pothole_1.jpg',
        content_type: 'image/jpeg',
        size_bytes: 2048,
        visual_summary: 'Filename indicates road/pothole damage.',
        detected_issue_tags: ['road_damage'],
        suggested_category_hint: 'Road',
        authenticity_status: 'INCONCLUSIVE',
        provenance_risk: 'MEDIUM',
        provenance_signals: ['No camera EXIF metadata found (common on WhatsApp/social compression).'],
        confidence_note: 'Provenance check is probabilistic.',
      },
      {
        filename: 'pothole_2.png',
        content_type: 'image/png',
        size_bytes: 4096,
        visual_summary: 'Filename indicates waterlogged street.',
        detected_issue_tags: ['water_issue'],
        suggested_category_hint: 'Water',
        authenticity_status: 'LIKELY_AUTHENTIC',
        provenance_risk: 'LOW',
        provenance_signals: ['Camera EXIF metadata present.'],
        confidence_note: 'Provenance check is probabilistic.',
      },
    ],
  })

  render(
    <CitizenAssistant
      token="t"
      preset=""
      userEmail="a@b.c"
      userName="A"
      lang="en"
      grievances={[]}
      onOpen={() => {}}
      onSubmitted={() => {}}
    />,
  )

  const input = document.getElementById('citizen-evidence-upload') as HTMLInputElement
  const f1 = new File(['abc'], 'pothole_1.jpg', { type: 'image/jpeg' })
  const f2 = new File(['def'], 'pothole_2.png', { type: 'image/png' })
  fireEvent.change(input, { target: { files: [f1, f2] } })

  await screen.findByText('pothole_1.jpg')
  expect(analyzeIntakeImages).toHaveBeenCalledTimes(1)
  expect(screen.getByText(/INCONCLUSIVE · MEDIUM RISK/)).toBeTruthy()
  expect(screen.getByText(/No complaint is ever rejected automatically/)).toBeTruthy()
  expect(uploadCitizenEvidence).not.toHaveBeenCalled()
})
