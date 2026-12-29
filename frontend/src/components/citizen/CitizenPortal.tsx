import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchMyGrievances } from '../../api/intakeClient.ts'
import {
  CITIZEN_STRINGS,
  type CitizenDictionary,
  type CitizenUiLang,
} from '../../i18n/citizenStrings.ts'
import type { SubmittedGrievanceReceipt } from '../../types/intake.ts'
import type { CitizenGrievanceSummary } from '../../types/operations.ts'
import { CitizenAssistant } from './CitizenAssistant.tsx'
import { LanguageSelector } from '../ui/index.ts'
import { CitizenGrievanceTracking } from './CitizenGrievanceTracking.tsx'
import { CitizenHome } from './CitizenHome.tsx'
import type { DashboardLang } from './citizenDashboardCopy.ts'
import { CitizenSubmissionResult } from './CitizenSubmissionResult.tsx'
import './citizen.css'

type CitizenView =
  | 'home'
  | 'register'
  | 'result'
  | 'track'
  | 'conversational'
  | 'notifications'
  | 'profile'

interface CitizenPortalProps {
  token: string
  userEmail: string
  userName?: string
  onSignOut: () => void
}

export function CitizenPortal({
  token,
  userEmail,
  userName,
  onSignOut,
}: CitizenPortalProps) {
  const { t: tr, i18n } = useTranslation([
    'common',
    'citizen',
    'grievance',
    'tracking',
    'validation',
  ])

  const [view, setView] = useState<CitizenView>('home')
  const [grievances, setGrievances] = useState<CitizenGrievanceSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [receipt, setReceipt] = useState<SubmittedGrievanceReceipt | null>(null)
  const [trackingId, setTrackingId] = useState<string | null>(null)
  const [searchText, setSearchText] = useState('')
  const [preset, setPreset] = useState('')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false)

  const currentLocale = i18n.resolvedLanguage ?? i18n.language ?? 'en'
  const dashLang: DashboardLang =
    currentLocale === 'hi' ||
    currentLocale === 'mr' ||
    currentLocale === 'hi-Latn' ||
    currentLocale === 'gu' ||
    currentLocale === 'ur'
      ? currentLocale
      : 'en'

  const lang: CitizenUiLang =
    dashLang === 'hi' || dashLang === 'mr'
      ? dashLang
      : dashLang === 'hi-Latn'
        ? 'hi'
        : 'en'

  const fallbackName = useMemo(() => {
    const local = userEmail.split('@')[0]?.replace(/[._-]+/g, ' ').trim()
    if (!local) return tr('citizen:defaultCitizenName', { defaultValue: 'Citizen' })
    return local
      .split(/\s+/)
      .slice(0, 2)
      .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
      .join(' ')
  }, [userEmail, tr])

  const displayName = userName?.trim() || fallbackName
  const avatarLetter = displayName.charAt(0).toUpperCase() || 'C'

  const t: CitizenDictionary = useMemo(() => {
    const base = CITIZEN_STRINGS[lang]
    if (currentLocale === 'en') {
      return base
    }
    return {
      ...base,
      portalTitle: tr('citizen:portalTitle'),
      signOut: tr('common:signOut'),
      navHome: tr('citizen:navHome'),
      navRegister: tr('citizen:navRegister', { defaultValue: 'Write in a form' }),
      navTrack: tr('citizen:navTrack'),
      navConversational: tr('citizen:navConversational', { defaultValue: 'Tell us by chat' }),
      homeHeading: tr('citizen:homeHeading'),
      homeIntro: tr('citizen:homeSubtitle'),
      registerPrimary: tr('citizen:quickRegister'),
      trackSecondary: tr('citizen:quickTrack'),
      recentHeading: tr('citizen:recentHeading'),
      recentEmptyTitle: tr('citizen:noGrievancesTitle'),
      recentEmptyDesc: tr('citizen:noGrievancesDesc'),
      recentErrorTitle: tr('citizen:loadErrorTitle'),
      retry: tr('common:retry'),
      stepLabels: [
        tr('grievance:step1'),
        tr('grievance:step2'),
        tr('grievance:step3'),
        tr('grievance:step4'),
      ],
      step1Error: tr('validation:selectCategory'),
      titleLabel: tr('grievance:shortTitleLabel'),
      descLabel: tr('grievance:complaintDetailsLabel'),
      talukaLabel: tr('grievance:talukaLabel'),
      localityLabel: tr('grievance:localityLabel'),
      step3Heading: tr('grievance:voiceEvidenceHeading'),
      submitGrievance: tr('grievance:confirmSubmitBtn'),
      submitting: tr('grievance:submittingBtn'),
      back: tr('grievance:previousStep'),
      next: tr('grievance:nextStep'),
      resultHeading: tr('grievance:submittedHeading'),
      resultSubheading: tr('grievance:submittedDesc'),
      trackingIdLabel: tr('grievance:grievanceIdLabel'),
      submittedAtLabel: tr('grievance:createdAtLabel'),
      departmentLabel: tr('grievance:departmentLabel'),
      copyId: tr('common:copyId'),
      copiedId: tr('common:copied'),
      trackThisGrievance: tr('grievance:trackThisGrievance'),
      returnHome: tr('grievance:backToHome'),
      trackingHeading: tr('tracking:heading'),
      trackingSearchPlaceholder: tr('tracking:grievanceIdPlaceholder'),
      trackingSearchBtn: tr('tracking:trackButton'),
      trackingNotFoundTitle: tr('tracking:notFoundTitle'),
      trackingNotFoundDesc: tr('tracking:notFoundDesc'),
      trackingTimelineHeading: tr('tracking:timelineHeading'),
    }
  }, [lang, currentLocale, tr])

  const loadGrievances = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const items = await fetchMyGrievances(token)
      setGrievances(items)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load grievances.')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const items = await fetchMyGrievances(token)
        if (!cancelled) {
          setGrievances(items)
          setError(null)
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Unable to load grievances.')
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [token])

  function handleQuickSearch(e: FormEvent) {
    e.preventDefault()
    const id = searchText.trim()
    if (!id) return
    setTrackingId(id)
    setView('track')
  }

  const activeNav = view === 'result' || view === 'register' ? 'conversational' : view

  const navItems: {
    id: CitizenView
    label: string
    icon: string
    badge?: number
  }[] = [
    {
      id: 'home',
      label: tr('citizen:navHome', { defaultValue: 'Home' }),
      icon: 'M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z',
    },
    {
      id: 'conversational',
      label: { en: 'Report an issue', hi: 'शिकायत दर्ज करें', mr: 'तक्रार नोंदवा' }[lang],
      icon: 'M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H8l-4 3V6a1 1 0 0 1 1-1z',
    },
    {
      id: 'track',
      label: tr('citizen:navTrack', { defaultValue: 'Track' }),
      icon: 'M12 21s7-4.5 7-10a7 7 0 1 0-14 0c0 5.5 7 10 7 10zm0-7a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
    },
    {
      id: 'notifications',
      label: tr('citizen:navNotifications', { defaultValue: 'Notifications' }),
      icon: 'M18 8a6 6 0 1 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9zm-4.27 12a2 2 0 0 1-3.46 0',
      badge: grievances.length,
    },
    {
      id: 'profile',
      label: tr('citizen:navProfile', { defaultValue: 'Profile' }),
      icon: 'M20 21a8 8 0 1 0-16 0M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
    },
  ]

  return (
    <div
      className={`cz-app ${sidebarCollapsed ? 'is-collapsed' : ''}`} dir={dashLang === 'ur' ? 'rtl' : 'ltr'} > {/* Mobile drawer backdrop */} <div className={`cz-drawer-backdrop ${mobileDrawerOpen ? 'is-open' : ''}`}
        onClick={() => setMobileDrawerOpen(false)}
        aria-hidden="true"
      />

      {/* Collapsible desktop sidebar + mobile drawer */}
      <aside
        className={`cz-sidebar ${mobileDrawerOpen ? 'is-drawer-open' : ''}`} aria-label={tr('citizen:navigationLabel', { defaultValue: 'Citizen navigation' })} > <div className="cz-sidebar-top"> <div className="cz-brand-row"> <div className="cz-brand"> <span className="cz-logo-badge" aria-hidden="true"> <svg className="cz-logo-mark" viewBox="0 0 36 20" fill="currentColor"> <path d="M2 18L10 2l6 10 6-10 8 16h-6l-2-5-6 5-6-5-2 5H2z" /> </svg> </span> <div className="cz-brand-text"> <h1 className="cz-brand-title">HackFusion</h1> <div className="cz-brand-sub">{tr('citizen:portalTitle', { defaultValue: 'Citizen Portal' })}</div> </div> </div>  <button type="button" className="cz-collapse-btn" aria-label={ sidebarCollapsed ? tr('common:expandSidebar', { defaultValue: 'Expand sidebar' }) : tr('common:collapseSidebar', { defaultValue: 'Collapse sidebar' }) } onClick={() => setSidebarCollapsed((c) => !c)} > {sidebarCollapsed ? '»' : '«'} </button> </div>  <nav className="cz-nav-group"> {navItems.map((item) => ( <button key={item.id} type="button" className="cz-nav-item" title={item.label} aria-current={activeNav === item.id ? 'page' : undefined} onClick={() => { setView(item.id); setMobileDrawerOpen(false) }} > <span className="cz-nav-left"> <svg className="cz-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" > <path d={item.icon} /> </svg> <span className="cz-nav-label">{item.label}</span> </span> {item.badge !== undefined && item.badge > 0 && ( <span className="cz-nav-badge">{item.badge}</span> )} </button> ))} </nav> </div>  <div className="cz-sidebar-footer"> <div className="cz-user-chip"> <span className="cz-avatar" aria-hidden="true">{avatarLetter}</span> <div className="cz-user-meta"> <div className="cz-user-name">{displayName}</div> <div className="cz-user-email">{userEmail}</div> </div> </div> <button type="button" className="cz-signout-btn" onClick={onSignOut}> <span className="cz-signout-label">{tr('common:signOut', { defaultValue: 'Sign Out' })}</span> </button> </div> </aside>  {/* Main Content Column */} <div className="cz-main"> <header className="cz-topbar"> <div className="cz-topbar-left"> <button type="button" className="cz-mobile-menu-btn" aria-label={tr('common:openMenu', { defaultValue: 'Open menu' })} onClick={() => setMobileDrawerOpen(true)} > ☰ </button> <div className="cz-topbar-greeting"> <h1>{tr('citizen:greeting', { name: displayName, defaultValue: `Namaste, ${displayName}` })}</h1>
              <p>{tr('citizen:homeSubtitle', { defaultValue: 'Track and manage your civic grievances in one place.' })}</p>
            </div>
          </div>

          <div className="cz-topbar-actions">
            <button type="button" className="db-tab report-btn" onClick={() => { setPreset(''); setView('conversational') }}>
              {{ en: 'Report an issue', hi: 'शिकायत दर्ज करें', mr: 'तक्रार नोंदवा' }[lang]}
            </button>
            <form className="cz-search-form" onSubmit={handleQuickSearch}>
              <input
                type="search"
                className="cz-search-input"
                aria-label={tr('tracking:grievanceIdPlaceholder', { defaultValue: 'Search grievance ID...' })}
                placeholder={tr('tracking:grievanceIdPlaceholder', { defaultValue: 'Search grievance ID...' })}
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
              />
              <button type="submit" className="cz-search-btn">
                {tr('tracking:trackButton', { defaultValue: 'Track' })}
              </button>
            </form>

            <LanguageSelector variant="select" />

            <button
              type="button"
              className="cz-icon-btn"
              aria-label={tr('citizen:navNotifications', { defaultValue: 'Notifications' })}
              onClick={() => setView('notifications')}
            >
              <span aria-hidden="true">🔔</span>
              {grievances.length > 0 && (
                <span className="cz-bell-dot">{grievances.length}</span>
              )}
            </button>

            <button
              type="button"
              className="cz-icon-btn"
              aria-label={tr('citizen:navProfile', { defaultValue: 'Profile' })}
              onClick={() => setView('profile')}
            >
              <span className="cz-avatar" style={{ width: '30px', height: '30px' }}>
                {avatarLetter}
              </span>
            </button>
          </div>
        </header>

        <main className="cz-content-wrap">
          {view === 'home' && (
            <CitizenHome
              t={t}
              lang={dashLang}
              userName={displayName}
              grievances={grievances}
              loading={loading}
              error={error}
              onRetry={() => void loadGrievances()}
              onStartRegister={(c) => {
                setPreset(c ?? '')
                setView('register')
              }}
              onOpenTracking={(id) => {
                setTrackingId(id ?? null)
                setView('track')
              }}
            />
          )}

          {view === 'result' && receipt && (
            <CitizenSubmissionResult
              t={t}
              receipt={receipt}
              onTrack={(id) => {
                setTrackingId(id)
                setView('track')
              }}
              onReturnHome={() => setView('home')}
            />
          )}

          {view === 'track' && (
            <CitizenGrievanceTracking
              token={token}
              userName={displayName}
              t={t}
              initialGrievanceId={trackingId}
              onReport={() => {
                setPreset('')
                setView('register')
              }}
            />
          )}

          {(view === 'conversational' || view === 'register') && (
            <CitizenAssistant preset={preset} token={token} userEmail={userEmail} userName={displayName}
              lang={lang} grievances={grievances}
              onOpen={(id) => { setTrackingId(id); setView('track') }}
              onSubmitted={(next) => { setReceipt(next); setTrackingId(next.grievance_id); void loadGrievances(); setView('result') }} />
          )}

          {view === 'notifications' && (
            <section className="cz-card">
              <h2 className="cz-card-title" style={{ marginBottom: '0.85rem' }}>
                {tr('citizen:navNotifications', { defaultValue: 'Notifications' })}
              </h2>
              {grievances.length === 0 ? (
                <p className="cz-meta">
                  {tr('citizen:noNotifications', { defaultValue: 'No notifications yet.' })}
                </p>
              ) : (
                <ul className="cz-notif-list">
                  {grievances.map((g) => (
                    <li
                      key={g.grievance_id}
                      className="cz-notif-item"
                      onClick={() => {
                        setTrackingId(g.grievance_id)
                        setView('track')
                      }}
                    >
                      <strong>{g.grievance_id}</strong> — {g.status}
                      <div className="cz-meta">{g.title}</div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {view === 'profile' && (
            <section className="cz-card" style={{ maxWidth: '520px' }}>
              <h2 className="cz-card-title" style={{ marginBottom: '0.85rem' }}>
                {tr('citizen:navProfile', { defaultValue: 'Profile' })}
              </h2>
              <p>
                <strong>{tr('common:nameLabel', { defaultValue: 'Name' })}:</strong> {displayName}
              </p>
              <p>
                <strong>{tr('common:emailLabel', { defaultValue: 'Email' })}:</strong> {userEmail}
              </p>
              <div style={{ marginTop: '1rem' }}>
                <button type="button" className="cz-signout-btn" onClick={onSignOut}>
                  {tr('common:signOut', { defaultValue: 'Sign Out' })}
                </button>
              </div>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}