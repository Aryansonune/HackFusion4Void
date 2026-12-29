import { useTranslation } from 'react-i18next'
import '../../i18n/index.ts'
import { SUPPORTED_LOCALES, type SupportedLocale } from '../../i18n/types.ts'

export interface LanguageSelectorProps {
  variant?: 'buttons' | 'select'
  className?: string
}

export function LanguageSelector({
  variant = 'buttons',
  className = '',
}: LanguageSelectorProps) {
  const { i18n, t } = useTranslation('common')
  const current = (i18n.resolvedLanguage ?? i18n.language ?? 'en') as SupportedLocale

  function handleChange(nextLocale: SupportedLocale) {
    void i18n.changeLanguage(nextLocale)
  }

  if (variant === 'select') {
    return (
      <label className={['hf-lang-select-wrap', className].filter(Boolean).join(' ')}>
        <span className="hf-sr-only">{t('languageLabel')}</span>
        <select
          aria-label={t('languageLabel')}
          className="hf-select hf-lang-select"
          value={current}
          onChange={(e) => handleChange(e.target.value as SupportedLocale)}
        >
          {SUPPORTED_LOCALES.map((loc) => (
            <option key={loc.code} value={loc.code} dir={loc.dir}>
              {loc.nativeLabel}
            </option>
          ))}
        </select>
      </label>
    )
  }

  return (
    <div
      className={['cz-lang-group', className].filter(Boolean).join(' ')}
      role="group"
      aria-label={t('languageLabel')}
    >
      {SUPPORTED_LOCALES.map((loc) => {
        const active = current === loc.code
        return (
          <button
            key={loc.code}
            type="button"
            className={`cz-lang-btn ${active ? 'active' : ''}`}
            aria-pressed={active}
            lang={loc.code}
            dir={loc.dir}
            onClick={() => handleChange(loc.code)}
          >
            {loc.shortLabel}
          </button>
        )
      })}
    </div>
  )
}
