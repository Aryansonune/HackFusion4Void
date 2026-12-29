import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { getLocaleDir } from './format.ts'
import { en } from './locales/en.ts'
import { gu } from './locales/gu.ts'
import { hiLatn } from './locales/hi-Latn.ts'
import { hi } from './locales/hi.ts'
import { mr } from './locales/mr.ts'
import { ur } from './locales/ur.ts'
import { SUPPORTED_LOCALES, type SupportedLocale } from './types.ts'

export const LOCALE_STORAGE_KEY = 'hf_ui_locale'

export const I18N_NAMESPACES = [
  'common',
  'auth',
  'citizen',
  'grievance',
  'tracking',
  'officer',
  'ai',
  'admin',
  'validation',
  'notifications',
] as const

export const resources = {
  en,
  hi,
  mr,
  'hi-Latn': hiLatn,
  gu,
  ur,
} as const

export function isSupportedLocale(value: string | null | undefined): value is SupportedLocale {
  return SUPPORTED_LOCALES.some((l) => l.code === value)
}

export function readStoredLocale(): SupportedLocale {
  if (typeof window === 'undefined') return 'en'
  try {
    const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY)
    if (isSupportedLocale(stored)) return stored
  } catch {
    // Ignore storage access errors in restricted environments
  }
  return 'en'
}

export function applyDocumentLocale(locale: string): void {
  if (typeof document === 'undefined') return
  const resolved = isSupportedLocale(locale) ? locale : 'en'
  document.documentElement.lang = resolved
  document.documentElement.dir = getLocaleDir(resolved)
}

export function persistLocale(locale: string): void {
  if (typeof window === 'undefined' || !isSupportedLocale(locale)) return
  try {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, locale)
  } catch {
    // Ignore storage access errors
  }
}

const initialLocale = readStoredLocale()
applyDocumentLocale(initialLocale)

if (!i18n.isInitialized) {
  void i18n.use(initReactI18next).init({
    resources: resources as unknown as Record<string, Record<string, Record<string, string>>>,
    lng: initialLocale,
    fallbackLng: 'en',
    ns: [...I18N_NAMESPACES],
    defaultNS: 'common',
    interpolation: {
      escapeValue: false,
    },
    react: {
      useSuspense: false,
    },
  })

  i18n.on('languageChanged', (nextLang) => {
    applyDocumentLocale(nextLang)
    persistLocale(nextLang)
  })
}

export default i18n
