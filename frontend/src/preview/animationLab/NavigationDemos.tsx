import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'

type DemoLang = 'en' | 'hi' | 'mr'

const LANG_COPY: Record<
  DemoLang,
  { label: string; title: string; subtitle: string; cta: string }
> = {
  en: {
    label: 'English',
    title: 'Submit & Track Civic Grievance',
    subtitle: 'Describe your issue and follow department updates.',
    cta: 'Submit Grievance',
  },
  hi: {
    label: 'हिन्दी',
    title: 'नागरिक शिकायत दर्ज करें और ट्रैक करें',
    subtitle: 'अपनी समस्या लिखें और विभाग के अपडेट देखें।',
    cta: 'शिकायत दर्ज करें',
  },
  mr: {
    label: 'मराठी',
    title: 'नागरी तक्रार नोंदवा आणि स्थिती पहा',
    subtitle: 'तुमची समस्या नोंदवा आणि विभागाचे अपडेट पहा.',
    cta: 'तक्रार नोंदवा',
  },
}

interface NavigationDemosProps {
  reducedMotion: boolean
  onOpenPalette: () => void
}

export function NavigationDemos({ reducedMotion, onOpenPalette }: NavigationDemosProps) {
  const [navTab, setNavTab] = useState<'citizen' | 'officer' | 'ai'>('citizen')
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)
  const [lastMenuAction, setLastMenuAction] = useState<string>('None')
  const [lang, setLang] = useState<DemoLang>('en')

  useEffect(() => {
    if (!menuOpen) return
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') setMenuOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [menuOpen])

  const activeCopy = LANG_COPY[lang]

  return (
    <section id="sec-nav-search" className="alab-section" aria-labelledby="h-nav-search">
      <div className="alab-section-head">
        <h2 id="h-nav-search" className="alab-section-title">
          A. Navigation &amp; Search
        </h2>
        <span className="alab-source-tag">
          Tab Pill Glide · Search Expand · Origin Aware Menu · Ctrl+K Palette · Language Switch
        </span>
      </div>

      <div className="alab-grid-2">
        {/* Tab Pill Glide */}
        <div className="alab-box">
          <p className="alab-box-label">Tab Pill Glide</p>
          <p className="alab-box-meta">
            HackFusion use case: switching Citizen Portal or Officer Workspace views cleanly.
          </p>
          <div className="alab-tabs" role="tablist" aria-label="Workspace mode tabs">
            {(
              [
                { id: 'citizen', label: 'Citizen Portal' },
                { id: 'officer', label: 'Officer Desk' },
                { id: 'ai', label: 'AI Review' },
              ] as const
            ).map((t) => {
              const selected = navTab === t.id
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className="alab-tab-btn"
                  onClick={() => setNavTab(t.id)}
                >
                  {selected && (
                    <motion.span
                      layoutId="alab-nav-glide"
                      className="alab-tab-indicator"
                      transition={
                        reducedMotion
                          ? { duration: 0 }
                          : { type: 'spring', stiffness: 380, damping: 32 }
                      }
                    />
                  )}
                  <span className="alab-tab-label">{t.label}</span>
                </button>
              )
            })}
          </div>
          <p className="alab-field-msg" style={{ marginTop: '0.75rem' }}>
            Active view: <strong>{navTab.toUpperCase()}</strong>
          </p>
        </div>

        {/* Search Expand */}
        <div className="alab-box">
          <p className="alab-box-label">Search Expand</p>
          <p className="alab-box-meta">
            HackFusion use case: compact-to-expanded grievance ID or keyword search in Officer Queue.
          </p>
          <div className="alab-btn-row">
            <motion.div
              animate={{ width: searchOpen ? '250px' : '150px' }}
              transition={reducedMotion ? { duration: 0 } : { duration: 0.2 }}
              style={{ maxWidth: '100%' }}
            >
              <input
                type="search"
                aria-label="Expandable grievance search"
                className="alab-input-plain"
                placeholder={searchOpen ? 'Search #HG-2026-041 or Ward…' : 'Search queue…'}
                value={searchQuery}
                onFocus={() => setSearchOpen(true)}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </motion.div>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => {
                setSearchQuery('')
                setSearchOpen((o) => !o)
              }}
            >
              {searchOpen ? 'Collapse' : 'Expand'}
            </button>
          </div>
          {searchQuery && (
            <p className="alab-field-msg">Filtering preview by: &ldquo;{searchQuery}&rdquo;</p>
          )}
        </div>

        {/* Origin Aware Menu & Command Palette */}
        <div className="alab-box">
          <p className="alab-box-label">Origin Aware Menu &amp; Command Palette (Ctrl+K)</p>
          <p className="alab-box-meta">
            HackFusion use case: contextual officer case actions &amp; keyboard-first navigation.
          </p>
          <div className="alab-btn-row" style={{ position: 'relative' }}>
            <div style={{ position: 'relative' }}>
              <button
                type="button"
                className="alab-btn secondary"
                aria-expanded={menuOpen}
                aria-haspopup="menu"
                onClick={() => setMenuOpen((o) => !o)}
              >
                Case Actions ▾
              </button>
              <AnimatePresence>
                {menuOpen && (
                  <motion.div
                    role="menu"
                    className="alab-menu-popover"
                    style={{ transformOrigin: 'top left' }}
                    initial={reducedMotion ? false : { opacity: 0, scale: 0.94, y: -4 }}
                    animate={{ opacity: 1, scale: 1, y: 0 }}
                    exit={reducedMotion ? undefined : { opacity: 0, scale: 0.94, y: -4 }}
                    transition={{ duration: 0.14 }}
                  >
                    {['Inspect History', 'Open AI Investigation', 'Draft Citizen Update'].map(
                      (item) => (
                        <button
                          key={item}
                          type="button"
                          role="menuitem"
                          className="alab-menu-item"
                          onClick={() => {
                            setLastMenuAction(item)
                            setMenuOpen(false)
                          }}
                        >
                          {item}
                        </button>
                      ),
                    )}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            <button type="button" className="alab-btn" onClick={onOpenPalette}>
              Open Command Palette (Ctrl+K)
            </button>
          </div>
          <p className="alab-field-msg">Last menu action: {lastMenuAction}</p>
        </div>

        {/* Language Switch */}
        <div className="alab-box">
          <p className="alab-box-label">Language Switch (मराठी / हिन्दी / English)</p>
          <p className="alab-box-meta">
            HackFusion use case: calm multilingual label transitions in Citizen Portal.
          </p>
          <div className="alab-btn-row" role="group" aria-label="Preview language switcher">
            {(['en', 'hi', 'mr'] as const).map((code) => (
              <button
                key={code}
                type="button"
                className={`alab-btn ${lang === code ? '' : 'secondary'}`}
                aria-pressed={lang === code}
                onClick={() => setLang(code)}
              >
                {LANG_COPY[code].label}
              </button>
            ))}
          </div>
          <AnimatePresence mode="wait">
            <motion.div
              key={lang}
              initial={reducedMotion ? false : { opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={effectiveExit(reducedMotion)}
              transition={{ duration: 0.16 }}
              style={{
                marginTop: '0.85rem',
                paddingTop: '0.75rem',
                borderTop: '1px solid #e5e5e5',
              }}
            >
              <strong style={{ display: 'block', fontSize: '0.94rem' }}>{activeCopy.title}</strong>
              <span style={{ display: 'block', fontSize: '0.84rem', color: '#525252', margin: '0.2rem 0 0.5rem' }}>
                {activeCopy.subtitle}
              </span>
              <span className="alab-source-tag">{activeCopy.cta}</span>
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
    </section>
  )
}

function effectiveExit(reduced: boolean) {
  return reduced ? undefined : { opacity: 0, y: -4 }
}
