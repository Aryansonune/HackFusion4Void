import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LandingPage } from '../components/landing/LandingPage.tsx'
import { formatLocaleDateTime, formatLocaleNumber, getLocaleDir } from './format.ts'
import i18n, { I18N_NAMESPACES, LOCALE_STORAGE_KEY, resources } from './index.ts'
import { SUPPORTED_LOCALES } from './types.ts'

function extractPlaceholders(value: string): string[] {
  const matches = value.match(/\{\{[a-zA-Z0-9_]+\}\}/g) ?? []
  return [...new Set(matches)].sort()
}

describe('Phase 4.15.6+ Application-Wide i18n Validation', () => {
  afterEach(async () => {
    await i18n.changeLanguage('en')
    window.localStorage.clear()
    vi.restoreAllMocks()
  })

  it('validates all 6 locales have zero missing/extra/empty keys and matching interpolation variables across all 10 namespaces', () => {
    const canonical = resources.en
    const localeCodes = SUPPORTED_LOCALES.map((l) => l.code)
    expect(localeCodes).toEqual(['en', 'hi', 'mr', 'hi-Latn', 'gu', 'ur'])

    for (const locale of localeCodes) {
      const bundle = resources[locale]
      expect(Object.keys(bundle).sort()).toEqual([...I18N_NAMESPACES].sort())

      for (const ns of I18N_NAMESPACES) {
        const enNs = canonical[ns] as Record<string, string>
        const targetNs = bundle[ns] as Record<string, string>

        const enKeys = Object.keys(enNs).sort()
        const targetKeys = Object.keys(targetNs).sort()

        // 0 missing and 0 extra keys
        expect(targetKeys, `${locale}:${ns} key parity`).toEqual(enKeys)

        for (const key of enKeys) {
          const val = targetNs[key]
          expect(typeof val, `${locale}:${ns}.${key} type`).toBe('string')
          expect(val.trim().length, `${locale}:${ns}.${key} non-empty`).toBeGreaterThan(0)
          expect(
            extractPlaceholders(val),
            `${locale}:${ns}.${key} interpolation parity`,
          ).toEqual(extractPlaceholders(enNs[key]))
        }
      }
    }
  })

  it('switches between all 6 languages, persists to localStorage, and sets RTL for Urdu and LTR otherwise', async () => {
    for (const loc of SUPPORTED_LOCALES) {
      await i18n.changeLanguage(loc.code)
      expect(document.documentElement.lang).toBe(loc.code)
      expect(document.documentElement.dir).toBe(loc.code === 'ur' ? 'rtl' : 'ltr')
      expect(getLocaleDir(loc.code)).toBe(loc.dir)
      expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe(loc.code)
    }

    // Switching back from Urdu to English restores LTR
    await i18n.changeLanguage('ur')
    expect(document.documentElement.dir).toBe('rtl')
    await i18n.changeLanguage('en')
    expect(document.documentElement.dir).toBe('ltr')
  })

  it('formats dates and numbers using locale-aware Intl formatters', () => {
    const iso = '2026-12-25T10:30:00Z'
    for (const loc of SUPPORTED_LOCALES) {
      const formattedDate = formatLocaleDateTime(iso, loc.code)
      const formattedNum = formatLocaleNumber(1234, loc.code)
      expect(formattedDate.length).toBeGreaterThan(4)
      expect(formattedNum.length).toBeGreaterThan(0)
    }
    expect(formatLocaleDateTime(null, 'en')).toBe('—')
  })

  it('updates LandingPage live across Hinglish (hi-Latn) and Urdu (ur) RTL without losing form input', () => {
    render(<LandingPage onSelectRole={vi.fn()} />)

    const sampleInput = screen.getByPlaceholderText(/Example: Water pipe/i) as HTMLTextAreaElement
    fireEvent.change(sampleInput, { target: { value: 'Water leak near school' } })

    const selector = screen.getByLabelText(/Language/i) as HTMLSelectElement
    fireEvent.change(selector, { target: { value: 'hi-Latn' } })

    expect(sampleInput.value).toBe('Water leak near school')
    expect(document.documentElement.dir).toBe('ltr')

    fireEvent.change(selector, { target: { value: 'ur' } })
    expect(document.documentElement.dir).toBe('rtl')
    expect(document.documentElement.lang).toBe('ur')
    expect(sampleInput.value).toBe('Water leak near school')

    fireEvent.change(selector, { target: { value: 'en' } })
    expect(document.documentElement.dir).toBe('ltr')
  })
})
