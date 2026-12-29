import { SUPPORTED_LOCALES, type SupportedLocale } from './types.ts'

export function getIntlLocale(locale: string): string {
  const found = SUPPORTED_LOCALES.find((l) => l.code === locale)
  return found ? found.intlLocale : 'en-IN'
}

export function getLocaleDir(locale: string): 'ltr' | 'rtl' {
  const found = SUPPORTED_LOCALES.find((l) => l.code === locale)
  return found ? found.dir : 'ltr'
}

export function formatLocaleDateTime(
  iso: string | null | undefined,
  locale: SupportedLocale | string,
): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  try {
    return new Intl.DateTimeFormat(getIntlLocale(locale), {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    }).format(date)
  } catch {
    return iso
  }
}

export function formatLocaleNumber(
  value: number,
  locale: SupportedLocale | string,
): string {
  try {
    return new Intl.NumberFormat(getIntlLocale(locale)).format(value)
  } catch {
    return String(value)
  }
}
