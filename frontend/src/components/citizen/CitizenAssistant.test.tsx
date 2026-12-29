import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { createTextIntakeDraft } from '../../api/intakeClient.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'

vi.mock('../../api/intakeClient.ts', () => ({
  fetchCategories: vi.fn(() => Promise.resolve([])),
  createTextIntakeDraft: vi.fn(() => new Promise(() => {})),
  patchIntakeDraft: vi.fn(),
  confirmIntakeDraft: vi.fn(),
  uploadVoiceIntake: vi.fn(),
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
