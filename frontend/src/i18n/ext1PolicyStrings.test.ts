import { describe, expect, it } from 'vitest'
import {
  EXT1_POLICY_STRINGS,
  normalizeExt1Locale,
  resolveExt1String,
  type Ext1PolicyKey,
} from './ext1PolicyStrings.ts'
import { SUPPORTED_LOCALES } from './types.ts'

describe('ext1PolicyStrings localization', () => {
  const keys = Object.keys(EXT1_POLICY_STRINGS.en) as Ext1PolicyKey[]

  it('defines every key with non-empty strings across all 6 supported locales', () => {
    const codes = SUPPORTED_LOCALES.map((l) => l.code)
    expect(codes).toEqual(['en', 'hi', 'mr', 'hi-Latn', 'gu', 'ur'])

    for (const locale of codes) {
      const dict = EXT1_POLICY_STRINGS[locale]
      expect(dict).toBeDefined()
      for (const k of keys) {
        expect(typeof dict[k]).toBe('string')
        expect(dict[k].trim().length).toBeGreaterThan(0)
      }
    }
  })

  it('interpolates version and SLA day values without translating identifiers', () => {
    expect(resolveExt1String('en', 'followUpHeading', { version: 'V3' })).toBe(
      'Additional details requested (Policy V3)',
    )
    expect(resolveExt1String('hi', 'slaSnapshotLabel', { version: 'V2', days: 7 })).toContain('V2')
    expect(resolveExt1String('hi', 'slaSnapshotLabel', { version: 'V2', days: 7 })).toContain('7')
    expect(resolveExt1String('mr', 'slaLegacyLabel', { days: 5 })).toContain('5')
    expect(resolveExt1String('ur', 'slaSnapshotLabel', { version: 'V4', days: 3 })).toContain('V4')
  })

  it('keeps Hinglish distinct from English and Hindi Devanagari', () => {
    expect(resolveExt1String('hi-Latn', 'followUpSubmit')).not.toBe(
      resolveExt1String('en', 'followUpSubmit'),
    )
    expect(resolveExt1String('hi-Latn', 'followUpSubmit')).not.toBe(
      resolveExt1String('hi', 'followUpSubmit'),
    )
    expect(resolveExt1String('hi-Latn', 'booleanYes')).toBe('Haan')
  })

  it('falls back safely to English for missing, empty, or unsupported locales', () => {
    expect(normalizeExt1Locale(undefined)).toBe('en')
    expect(normalizeExt1Locale('')).toBe('en')
    expect(normalizeExt1Locale('fr-FR')).toBe('en')
    expect(normalizeExt1Locale('hi-latn')).toBe('hi-Latn')
    expect(normalizeExt1Locale('mr-IN')).toBe('mr')
    expect(normalizeExt1Locale('gu-IN')).toBe('gu')
    expect(normalizeExt1Locale('ur-PK')).toBe('ur')

    expect(resolveExt1String('de', 'followUpSubmit')).toBe('Submit additional details')
    expect(resolveExt1String(null, 'slaClockAriaLabel')).toBe('Service deadline status')
  })

  it('returns the raw key safely when an unknown key is requested', () => {
    expect(resolveExt1String('mr', 'nonexistentKey' as Ext1PolicyKey)).toBe('nonexistentKey')
  })

  it('provides non-empty accessibility labels in all locales', () => {
    for (const { code } of SUPPORTED_LOCALES) {
      expect(resolveExt1String(code, 'followUpFormAriaLabel').length).toBeGreaterThan(0)
      expect(resolveExt1String(code, 'slaClockAriaLabel').length).toBeGreaterThan(0)
    }
  })
})
