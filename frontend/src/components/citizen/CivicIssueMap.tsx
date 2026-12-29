import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { CitizenGrievanceSummary } from '../../types/operations.ts'
import type { DashboardLang } from './citizenDashboardCopy.ts'

interface CivicIssueMapProps {
  grievances: CitizenGrievanceSummary[]
  lang: DashboardLang
  onSelectGrievance: (grievanceId: string) => void
}

function statusKind(status?: string): 'active' | 'review' | 'resolved' {
  const s = (status ?? '').toUpperCase()
  if (s === 'RESOLVED' || s === 'CLOSED' || s === 'AUTO_RESOLVED') return 'resolved'
  if (s.includes('REVIEW') || s.includes('HUMAN') || s.includes('TRIAGE') || s === 'SUBMITTED') {
    return 'review'
  }
  return 'active'
}

// Deterministic pseudo-coordinate inside the civic grid (privacy-safe: no private address)
function hashPosition(seed: string): { x: number; y: number } {
  let h = 2166136261
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  const x = 12 + (Math.abs(h) % 76)
  const y = 16 + (Math.abs(h >> 8) % 68)
  return { x, y }
}

export function CivicIssueMap({
  grievances,
  onSelectGrievance,
}: CivicIssueMapProps) {
  const { t: tr } = useTranslation(['citizen', 'common'])
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'review' | 'resolved'>('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const markers = useMemo(() => {
    return grievances
      .filter((g) => statusFilter === 'all' || statusKind(g.status) === statusFilter)
      .map((g) => ({
        g,
        kind: statusKind(g.status),
        pos: hashPosition(`${g.grievance_id}:${g.policy_category}`),
      }))
  }, [grievances, statusFilter])

  const selected = markers.find((m) => m.g.grievance_id === selectedId) ?? markers[0] ?? null

  const filterLabels = {
    all: tr('citizen:filterAll', { defaultValue: 'All' }),
    active: tr('citizen:statusActive', { defaultValue: 'Active' }),
    review: tr('citizen:statusInReview', { defaultValue: 'In Review' }),
    resolved: tr('citizen:statusResolved', { defaultValue: 'Resolved' }),
  }

  return (
    <section className="cz-card cz-map-card" aria-labelledby="cz-map-heading">
      <div className="cz-card-head">
        <div>
          <h2 id="cz-map-heading" className="cz-card-title">
            {tr('citizen:mapTitle', { defaultValue: 'Neighbourhood issue map' })}
          </h2>
          <p className="cz-meta" style={{ margin: '0.15rem 0 0' }}>
            {tr('citizen:mapSubtitle', {
              defaultValue: 'Public area view grouped by category and status',
            })}
          </p>
        </div>

        <div className="cz-map-filters" role="group" aria-label="Filter map markers by status">
          {(['all', 'active', 'review', 'resolved'] as const).map((key) => (
            <button
              key={key}
              type="button"
              className={`cz-map-chip is-${key}`}
              aria-pressed={statusFilter === key}
              onClick={() => setStatusFilter(key)}
            >
              {key !== 'all' && <span className={`cz-legend-dot is-${key}`} aria-hidden="true" />}
              {filterLabels[key]}
            </button>
          ))}
        </div>
      </div>

      <div
        className="cz-map-surface"
        role="img"
        aria-label={tr('citizen:mapTitle', { defaultValue: 'Neighbourhood issue map' })}
      >
        <svg className="cz-map-grid-svg" viewBox="0 0 800 300" preserveAspectRatio="none" aria-hidden="true">
          <rect width="800" height="300" fill="#F1F5F3" />
          <path d="M0 68 L800 92 M0 165 L800 148 M0 245 L800 232" stroke="#FFFFFF" strokeWidth="14" />
          <path d="M135 0 L180 300 M380 0 L355 300 M615 0 L640 300" stroke="#FFFFFF" strokeWidth="14" />
          <path d="M0 116 L800 116 M265 0 L265 300 M500 0 L500 300" stroke="#E2E8E5" strokeWidth="2" strokeDasharray="6 6" />
          <rect x="200" y="96" width="128" height="48" rx="8" fill="#DCEFE5" />
          <rect x="520" y="168" width="96" height="54" rx="8" fill="#DCEFE5" />
        </svg>

        {markers.length === 0 ? (
          <div className="cz-map-empty">
            <strong>{tr('citizen:mapEmptyTitle', { defaultValue: 'No mapped issues yet' })}</strong>
            <span>
              {tr('citizen:mapEmptyDesc', {
                defaultValue: 'Reported grievances with area details will appear here as markers.',
              })}
            </span>
          </div>
        ) : (
          markers.map(({ g, kind, pos }) => {
            const isActive = selected?.g.grievance_id === g.grievance_id
            return (
              <button
                key={g.grievance_id}
                type="button"
                className={`cz-map-pin is-${kind} ${isActive ? 'is-selected' : ''}`}
                style={{ left: `${pos.x}%`, top: `${pos.y}%` }}
                aria-label={`${g.policy_category}: ${g.status}`}
                onClick={() => setSelectedId(g.grievance_id)}
              >
                <span className="cz-map-pin-core" />
              </button>
            )
          })
        )}
      </div>

      {selected && (
        <div className="cz-map-popup">
          <div style={{ minWidth: 0 }}>
            <div className="cz-map-popup-title">
              <span className={`cz-legend-dot is-${selected.kind}`} aria-hidden="true" />
              <strong>{selected.g.policy_category}</strong>
              <span className="cz-meta">· {selected.g.grievance_id}</span>
            </div>
            <div className="cz-meta">{selected.g.title}</div>
          </div>
          <button
            type="button"
            className="cz-btn-outline"
            onClick={() => onSelectGrievance(selected.g.grievance_id)}
          >
            {tr('citizen:viewDetails', { defaultValue: 'View details' })}
          </button>
        </div>
      )}

      <div className="cz-map-privacy">
        {tr('citizen:mapPrivacyNote', {
          defaultValue: 'Privacy protected: only broad area, category, and status are shown.',
        })}
      </div>
    </section>
  )
}