import { useState } from 'react'
import { type Row } from '../../api/adminClient.ts'
import { dispatchMockEscalation } from '../../api/operationsClient.ts'
import type { SlaAlertItem } from '../../types/operations.ts'
import { auditOutcome, formatIsoDate, safeText } from './adminUtils.ts'

interface AdminOverviewSectionProps {
  token: string
  grievances: Row[]
  totalGrievances: number
  departments: Row[]
  categories: Row[]
  users: Row[]
  slaAlerts: SlaAlertItem[]
  auditLogs: Row[]
  loading: boolean
  error: string
  globalQuery: string
  onRefresh: () => Promise<void>
  onOpenGrievanceFilter: (filter: { status?: string; department_id?: string; sensitive?: boolean }) => void
  onSelectGrievance: (grievanceId: string) => void
  onSelectRecord: (record: Row) => void
}

type OverviewTab = 'summary' | 'activity' | 'departments' | 'sla' | 'sensitive' | 'search'

export function AdminOverviewSection({
  token,
  grievances,
  totalGrievances,
  departments,
  categories,
  users,
  slaAlerts,
  auditLogs,
  loading,
  error,
  globalQuery,
  onRefresh,
  onOpenGrievanceFilter,
  onSelectGrievance,
  onSelectRecord,
}: AdminOverviewSectionProps) {
  const [tab, setTab] = useState<OverviewTab>('summary')
  const [activityFilter, setActivityFilter] = useState('')
  const [slaSeverityFilter, setSlaSeverityFilter] = useState('')
  const [slaDeptFilter, setSlaDeptFilter] = useState('')
  const [escalatingId, setEscalatingId] = useState<string | null>(null)
  const [escalateMsg, setEscalateMsg] = useState('')
  const [escalateErr, setEscalateErr] = useState('')
  const [confirmEscalateId, setConfirmEscalateId] = useState<string | null>(null)

  // Search filters
  const [searchId, setSearchId] = useState('')
  const [searchDept, setSearchDept] = useState('')
  const [searchCategory, setSearchCategory] = useState('')
  const [searchStatus, setSearchStatus] = useState('')
  const [searchPriority, setSearchPriority] = useState('')
  const [searchSensitive, setSearchSensitive] = useState<'' | 'true' | 'false'>('')
  const [searchOfficer, setSearchOfficer] = useState('')
  const [searchFrom, setSearchFrom] = useState('')
  const [searchTo, setSearchTo] = useState('')
  const [searchPage, setSearchPage] = useState(0)
  const pageSize = 15

  const deptName = (deptId: unknown) => {
    const match = departments.find((d) => String(d.department_id) === String(deptId))
    return match ? String(match.department_name ?? match.name ?? deptId) : safeText(deptId)
  }

  const countByStatus = (statuses: string[]) =>
    grievances.filter((g) => statuses.includes(String(g.status))).length

  const submittedCount = countByStatus(['SUBMITTED'])
  const activeCount = countByStatus(['UNDER_HUMAN_REVIEW', 'ASSIGNED', 'IN_PROGRESS'])
  const resolvedCount = countByStatus(['RESOLVED', 'CLOSED'])
  const disputedCount = countByStatus(['DISPUTED', 'REOPENED'])

  const sensitiveGrievances = grievances.filter(
    (g) => Boolean(g.policy_sensitive) || Boolean(g.policy_identity_hiding),
  )

  const breachedAlerts = slaAlerts.filter((a) => a.risk_level === 'BREACHED')
  const riskAlerts = slaAlerts.filter(
    (a) => a.risk_level === 'HIGH_BREACH_RISK' || a.risk_level === 'AT_RISK',
  )
  const normalAlerts = slaAlerts.filter((a) => a.risk_level === 'NORMAL')

  const compliancePct =
    slaAlerts.length > 0
      ? Math.round(((slaAlerts.length - breachedAlerts.length) / slaAlerts.length) * 100)
      : null

  // Real filing counts per day for the last 7 days (no placeholder bars)
  const lastDays = Array.from({ length: 7 }, (_, i) => {
    const d = new Date()
    d.setDate(d.getDate() - (6 - i))
    return d.toDateString()
  })
  const sparkBars = (rows: Row[], tone: string) => {
    const counts = lastDays.map((day) => rows.filter((g) => new Date(String(g.created_at)).toDateString() === day).length)
    const max = Math.max(...counts)
    if (max === 0) return <span className="ad-note">Nothing in the last 7 days</span>
    return (
      <div className={`ad-fx-bars ${tone}`} role="img" aria-label={`Filed per day, last 7 days: ${counts.join(', ')}`} title="Filed per day, last 7 days">
        {counts.map((n, i) => (
          <span key={i} style={{ height: n ? `${(n / max) * 100}%` : '2px' }} />
        ))}
      </div>
    )
  }
  const withStatus = (statuses: string[]) => grievances.filter((g) => statuses.includes(String(g.status)))
  const riskIds = new Set([...breachedAlerts, ...riskAlerts].map((a) => a.grievance_id))

  async function handleEscalate(grievanceId: string) {
    setEscalatingId(grievanceId)
    setEscalateErr('')
    setEscalateMsg('')
    try {
      const res = await dispatchMockEscalation(token, grievanceId)
      setEscalateMsg(
        `Escalated ${res.grievance_id} (${res.risk_level}) via webhook ${res.mock_webhook_id}.`,
      )
      setConfirmEscalateId(null)
      await onRefresh()
    } catch (err) {
      setEscalateErr(err instanceof Error ? err.message : 'Escalation failed.')
    } finally {
      setEscalatingId(null)
    }
  }

  const deptStats = departments.map((d) => {
    const did = String(d.department_id)
    const dRows = grievances.filter((g) => String(g.department_id) === did)
    const resolved = dRows.filter((g) => ['RESOLVED', 'CLOSED'].includes(String(g.status))).length
    const pending = dRows.filter((g) =>
      ['SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', 'IN_PROGRESS', 'DISPUTED', 'REOPENED'].includes(
        String(g.status),
      ),
    ).length
    const dAlerts = slaAlerts.filter((a) => a.department_id === did && a.risk_level === 'BREACHED').length
    const slaCompliance = dRows.length > 0 ? Math.round(((dRows.length - dAlerts) / dRows.length) * 100) : null
    return {
      department_id: did,
      name: String(d.department_name ?? d.name ?? did),
      total: dRows.length,
      pending,
      resolved,
      slaCompliance,
      breached: dAlerts,
    }
  })

  const maxDeptTotal = Math.max(1, ...deptStats.map((d) => d.total))

  // Search filtering
  const q = (globalQuery || searchId).trim().toLowerCase()
  const filteredSearch = grievances.filter((g) => {
    if (q && !JSON.stringify(g).toLowerCase().includes(q)) return false
    if (searchDept && String(g.department_id) !== searchDept) return false
    if (searchCategory && String(g.category_id) !== searchCategory) return false
    if (searchStatus && String(g.status) !== searchStatus) return false
    if (searchPriority && String(g.priority) !== searchPriority) return false
    if (searchSensitive === 'true' && !g.policy_sensitive) return false
    if (searchSensitive === 'false' && g.policy_sensitive) return false
    if (searchOfficer && String(g.assigned_officer_user_id ?? '') !== searchOfficer) return false
    if (searchFrom && String(g.created_at ?? '') < searchFrom) return false
    if (searchTo && String(g.created_at ?? '') > `${searchTo}T23:59:59`) return false
    return true
  })
  const pagedSearch = filteredSearch.slice(searchPage * pageSize, (searchPage + 1) * pageSize)

  const filteredActivity = auditLogs
    .filter((a) => (!activityFilter ? true : String(a.action) === activityFilter))
    .slice(0, 40)

  const filteredSla = slaAlerts.filter((a) => {
    if (slaSeverityFilter && a.risk_level !== slaSeverityFilter) return false
    if (slaDeptFilter && a.department_id !== slaDeptFilter) return false
    return true
  })

  const segTotal = Math.max(1, submittedCount + activeCount + resolvedCount + disputedCount)
  const arcLen = 220
  const arcOffset = arcLen - (arcLen * (compliancePct ?? 0)) / 100

  return (
    <div className="ad-fx-root">
      <div className="ad-subtabs" role="tablist" aria-label="Overview sections">
        {(
          [
            ['summary', 'Overview'],
            ['activity', 'Activity Feed'],
            ['departments', 'Departments'],
            ['sla', 'SLA & Escalation'],
            ['sensitive', 'Sensitive Cases'],
            ['search', 'Search & Filters'],
          ] as [OverviewTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div className="ad-error" role="alert">
          {error}{' '}
          <button type="button" onClick={() => void onRefresh()}>
            Retry
          </button>
        </div>
      )}

      {loading && (
        <div>
          <div className="ad-skeleton" />
          <div className="ad-skeleton" />
        </div>
      )}

      {!loading && tab === 'summary' && (
        <>
          {/* Flux-inspired Hero Row: Greeting + Quick Action Summary + Compliance Pulse Gauge */}
          <div className="ad-fx-hero">
            <div className="ad-fx-welcome">
              <span className="ad-fx-pill">Live Governance Snapshot</span>
              <h2>Platform Pulse</h2>
              <p className="ad-note">
                Monitoring <strong>{totalGrievances}</strong> grievances across{' '}
                <strong>{departments.length}</strong> departments and{' '}
                <strong>{users.filter((u) => u.role === 'OFFICER' && u.is_active).length}</strong> active
                officers.
              </p>
              <div className="ad-fx-quick-list">
                <button type="button" onClick={() => onOpenGrievanceFilter({ status: 'SUBMITTED' })}>
                  <span>New Intake</span>
                  <b>{submittedCount}</b>
                </button>
                <button type="button" onClick={() => onOpenGrievanceFilter({ status: 'DISPUTED' })}>
                  <span>Disputed</span>
                  <b>{disputedCount}</b>
                </button>
                <button type="button" onClick={() => onOpenGrievanceFilter({ sensitive: true })}>
                  <span>Sensitive</span>
                  <b>{sensitiveGrievances.length}</b>
                </button>
              </div>
            </div>

            <div className="ad-fx-gauge-card">
              <div className="ad-fx-card-head">
                <span>SLA Compliance Pulse</span>
                <span className="ad-badge">{slaAlerts.length} Tracked</span>
              </div>
              <svg viewBox="0 0 180 105" className="ad-fx-gauge" aria-label={compliancePct === null ? 'No SLA data' : `SLA Compliance ${compliancePct}%`}>
                <defs>
                  <linearGradient id="adGaugeGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                    <stop offset="0%" stopColor="#60a5fa" />
                    <stop offset="55%" stopColor="#2563eb" />
                    <stop offset="100%" stopColor="#16a34a" />
                  </linearGradient>
                </defs>
                <path
                  d="M 20 92 A 70 70 0 0 1 160 92"
                  fill="none"
                  stroke="#e2e8f0"
                  strokeWidth="14"
                  strokeLinecap="round"
                />
                <path
                  d="M 20 92 A 70 70 0 0 1 160 92"
                  fill="none"
                  stroke="url(#adGaugeGrad)"
                  strokeWidth="14"
                  strokeLinecap="round"
                  strokeDasharray={arcLen}
                  strokeDashoffset={arcOffset}
                  className="ad-fx-arc"
                />
                <text x="90" y="80" textAnchor="middle" className="ad-fx-gauge-val">
                  {compliancePct === null ? '—' : `${compliancePct}%`}
                </text>
                <text x="90" y="98" textAnchor="middle" className="ad-fx-gauge-sub">
                  {compliancePct === null ? 'No SLA data' : 'Within SLA'}
                </text>
              </svg>
              <div className="ad-fx-gauge-legend">
                <span><i style={{ background: '#16a34a' }} />Normal {normalAlerts.length}</span>
                <span><i style={{ background: '#f59e0b' }} />At Risk {riskAlerts.length}</span>
                <span><i style={{ background: '#dc2626' }} />Breached {breachedAlerts.length}</span>
              </div>
            </div>
          </div>

          {/* 4 Visual KPI Cards with Spark Bars + V14 Hover Lift */}
          <div className="ad-fx-kpi-grid">
            <button type="button" className="ad-fx-stat" onClick={() => onOpenGrievanceFilter({})}>
              <div className="ad-fx-stat-top">
                <span>Total Grievances</span>
                <span className="ad-badge">Live</span>
              </div>
              <b>{totalGrievances}</b>
              {sparkBars(grievances, '')}
            </button>

            <button
              type="button"
              className="ad-fx-stat"
              onClick={() => onOpenGrievanceFilter({ status: 'UNDER_HUMAN_REVIEW' })}
            >
              <div className="ad-fx-stat-top">
                <span>Active / Pending</span>
                <span className="ad-badge ad-badge-warn">Queue</span>
              </div>
              <b>{activeCount + submittedCount}</b>
              {sparkBars(withStatus(['SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', 'IN_PROGRESS']), 'is-amber')}
            </button>

            <button
              type="button"
              className="ad-fx-stat"
              onClick={() => onOpenGrievanceFilter({ status: 'RESOLVED' })}
            >
              <div className="ad-fx-stat-top">
                <span>Resolved / Closed</span>
                <span className="ad-badge is-green">Done</span>
              </div>
              <b>{resolvedCount}</b>
              {sparkBars(withStatus(['RESOLVED', 'CLOSED']), 'is-green')}
            </button>

            <button type="button" className="ad-fx-stat" onClick={() => setTab('sla')}>
              <div className="ad-fx-stat-top">
                <span>SLA Risk / Breached</span>
                <span className={`ad-badge ${breachedAlerts.length > 0 ? 'ad-badge-danger' : ''}`}>
                  SLA
                </span>
              </div>
              <b>{breachedAlerts.length + riskAlerts.length}</b>
              {sparkBars(grievances.filter((g) => riskIds.has(String(g.grievance_id))), 'is-red')}
            </button>
          </div>

          {/* Lower Visual Grid: Status Distribution Bar + Department Workload + Live Activity */}
          <div className="ad-fx-lower">
            <div className="ad-fx-panel">
              <div className="ad-fx-card-head">
                <h3>Status Breakdown</h3>
                <span className="ad-note">{grievances.length} loaded</span>
              </div>
              <div className="ad-fx-segbar" role="img" aria-label="Grievance status distribution">
                {submittedCount > 0 && (
                  <span
                    style={{ width: `${(submittedCount / segTotal) * 100}%`, background: '#3b82f6' }}
                    title={`Submitted: ${submittedCount}`}
                  />
                )}
                {activeCount > 0 && (
                  <span
                    style={{ width: `${(activeCount / segTotal) * 100}%`, background: '#f59e0b' }}
                    title={`Active: ${activeCount}`}
                  />
                )}
                {resolvedCount > 0 && (
                  <span
                    style={{ width: `${(resolvedCount / segTotal) * 100}%`, background: '#16a34a' }}
                    title={`Resolved: ${resolvedCount}`}
                  />
                )}
                {disputedCount > 0 && (
                  <span
                    style={{ width: `${(disputedCount / segTotal) * 100}%`, background: '#ef4444' }}
                    title={`Disputed: ${disputedCount}`}
                  />
                )}
              </div>
              <div className="ad-fx-seg-legend">
                <span><i style={{ background: '#3b82f6' }} />Submitted ({submittedCount})</span>
                <span><i style={{ background: '#f59e0b' }} />Active ({activeCount})</span>
                <span><i style={{ background: '#16a34a' }} />Resolved ({resolvedCount})</span>
                <span><i style={{ background: '#ef4444' }} />Disputed ({disputedCount})</span>
              </div>

              <h3 style={{ marginTop: '1.25rem' }}>Department Workload</h3>
              <div className="ad-fx-dept-bars">
                {deptStats.slice(0, 6).map((d) => (
                  <button
                    key={d.department_id}
                    type="button"
                    className="ad-fx-dept-row"
                    onClick={() => onOpenGrievanceFilter({ department_id: d.department_id })}
                  >
                    <span className="ad-fx-dept-name">{d.name}</span>
                    <span className="ad-fx-dept-track">
                      <span
                        className="ad-fx-dept-fill"
                        style={{ width: `${Math.max(d.total > 0 ? 12 : 0, (d.total / maxDeptTotal) * 100)}%` }}
                      />
                    </span>
                    <b>{d.total}</b>
                  </button>
                ))}
              </div>
            </div>

            <div className="ad-fx-panel">
              <div className="ad-fx-card-head">
                <h3>Recent Activity</h3>
                <button type="button" onClick={() => setTab('activity')}>
                  View All
                </button>
              </div>
              {auditLogs.length === 0 ? (
                <p className="ad-note">No audit activity recorded yet.</p>
              ) : (
                <ul className="ad-fx-timeline">
                  {auditLogs.slice(0, 6).map((ev) => (
                    <li key={String(ev.audit_id)}>
                      <span className="ad-fx-dot" aria-hidden="true" />
                      <div className="ad-fx-tl-body">
                        <strong>{safeText(ev.action)}</strong>
                        <span>
                          {safeText(ev.actor_type)} · {formatIsoDate(ev.created_at)}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          if (ev.resource_type === 'GRIEVANCE' && ev.resource_id) {
                            onSelectGrievance(String(ev.resource_id))
                          } else {
                            onSelectRecord(ev)
                          }
                        }}
                      >
                        Open
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </>
      )}

      {!loading && tab === 'activity' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>Live Operations Activity Feed</h2>
            <select
              aria-label="Filter activity action"
              value={activityFilter}
              onChange={(e) => setActivityFilter(e.target.value)}
            >
              <option value="">All actions</option>
              {[...new Set(auditLogs.map((a) => String(a.action)))].map((act) => (
                <option key={act} value={act}>
                  {act}
                </option>
              ))}
            </select>
          </div>
          {filteredActivity.length === 0 ? (
            <p className="ad-note">No audit activity records match the current filter.</p>
          ) : (
            <div className="ad-table">
              <table>
                <thead>
                  <tr>
                    <th>Timestamp</th>
                    <th>Actor</th>
                    <th>Action</th>
                    <th>Resource</th>
                    <th>Outcome</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filteredActivity.map((ev) => (
                    <tr key={String(ev.audit_id)}>
                      <td>{formatIsoDate(ev.created_at)}</td>
                      <td>{safeText(ev.actor_type)}</td>
                      <td>
                        <span className="ad-badge">{safeText(ev.action)}</span>
                      </td>
                      <td>
                        {safeText(ev.resource_type)}{' '}
                        {ev.resource_id ? `(${String(ev.resource_id).slice(0, 8)}…)` : ''}
                      </td>
                      <td>
                        <span className={`ad-badge ${auditOutcome(ev).className}`} title={auditOutcome(ev).title}>
                          {auditOutcome(ev).label}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={() => {
                            if (ev.resource_type === 'GRIEVANCE' && ev.resource_id) {
                              onSelectGrievance(String(ev.resource_id))
                            } else {
                              onSelectRecord(ev)
                            }
                          }}
                        >
                          Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {!loading && tab === 'departments' && (
        <div className="ad-card">
          <h2>Department Performance Overview</h2>
          <div className="ad-table">
            <table>
              <thead>
                <tr>
                  <th>Department</th>
                  <th>Total</th>
                  <th>Pending</th>
                  <th>Resolved</th>
                  <th>SLA Breached</th>
                  <th>SLA Compliance</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {deptStats.map((ds) => (
                  <tr key={ds.department_id}>
                    <td>{ds.name}</td>
                    <td>{ds.total}</td>
                    <td>{ds.pending}</td>
                    <td>{ds.resolved}</td>
                    <td>{ds.breached}</td>
                    <td style={{ minWidth: 140 }}>
                      {ds.slaCompliance === null ? (
                        '—'
                      ) : (
                        <div>
                          <span>{ds.slaCompliance}%</span>
                          <div className="ad-progress-track">
                            <div className="ad-progress-fill" style={{ width: `${ds.slaCompliance}%` }} />
                          </div>
                        </div>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={() => onOpenGrievanceFilter({ department_id: ds.department_id })}
                      >
                        View Queue
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!loading && tab === 'sla' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>SLA Risk & Escalation Center</h2>
            <select
              aria-label="Filter SLA risk"
              value={slaSeverityFilter}
              onChange={(e) => setSlaSeverityFilter(e.target.value)}
            >
              <option value="">All risk levels</option>
              <option value="BREACHED">BREACHED</option>
              <option value="HIGH_BREACH_RISK">HIGH_BREACH_RISK</option>
              <option value="AT_RISK">AT_RISK</option>
              <option value="NORMAL">NORMAL</option>
            </select>
            <select
              aria-label="Filter SLA department"
              value={slaDeptFilter}
              onChange={(e) => setSlaDeptFilter(e.target.value)}
            >
              <option value="">All departments</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>
                  {String(d.department_name ?? d.name ?? d.department_id)}
                </option>
              ))}
            </select>
          </div>
          {escalateMsg && <div className="ad-success">{escalateMsg}</div>}
          {escalateErr && <div className="ad-error">{escalateErr}</div>}
          {filteredSla.length === 0 ? (
            <p className="ad-note">No SLA alerts match the selected filters.</p>
          ) : (
            <div className="ad-table">
              <table>
                <thead>
                  <tr>
                    <th>Grievance</th>
                    <th>Department</th>
                    <th>Risk</th>
                    <th>Remaining</th>
                    <th>Escalated</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredSla.map((a) => {
                    const alreadyEsc = Boolean((a as unknown as Record<string, unknown>).already_escalated)
                    return (
                      <tr key={a.grievance_id}>
                        <td>
                          <button type="button" onClick={() => onSelectGrievance(a.grievance_id)}>
                            {a.grievance_id.slice(0, 8)}…
                          </button>
                        </td>
                        <td>{deptName(a.department_id)}</td>
                        <td>
                          <span
                            className={`ad-badge ${
                              a.risk_level === 'BREACHED'
                                ? 'ad-badge-danger'
                                : a.risk_level === 'HIGH_BREACH_RISK' || a.risk_level === 'AT_RISK'
                                  ? 'ad-badge-warn'
                                  : ''
                            }`}
                          >
                            {a.risk_level}
                          </span>
                        </td>
                        <td>{a.remaining_hours.toFixed(1)}h</td>
                        <td>{alreadyEsc ? 'Yes' : 'No'}</td>
                        <td>
                          <button
                            type="button"
                            className="ad-btn-primary"
                            disabled={alreadyEsc || escalatingId === a.grievance_id}
                            onClick={() => setConfirmEscalateId(a.grievance_id)}
                          >
                            {alreadyEsc ? 'Escalated' : 'Escalate'}
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {confirmEscalateId && (
            <div className="ad-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Escalation">
              <div className="ad-modal">
                <h3>Confirm SLA Escalation</h3>
                <p className="ad-note">
                  Dispatch escalation webhook for grievance <code>{confirmEscalateId}</code>?
                </p>
                <div className="ad-bar" style={{ marginTop: '1rem', marginBottom: 0 }}>
                  <button
                    type="button"
                    className="ad-btn-primary"
                    disabled={Boolean(escalatingId)}
                    onClick={() => void handleEscalate(confirmEscalateId)}
                  >
                    {escalatingId ? 'Escalating…' : 'Confirm'}
                  </button>
                  <button type="button" onClick={() => setConfirmEscalateId(null)}>
                    Cancel
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {!loading && tab === 'sensitive' && (
        <div className="ad-card">
          <h2>Sensitive & Identity-Hiding Monitoring</h2>
          <p className="ad-note" style={{ marginBottom: '0.85rem' }}>
            Protected cases require mandatory human review and are never auto-closed.
          </p>
          {sensitiveGrievances.length === 0 ? (
            <p className="ad-note">No sensitive or identity-hiding grievances found in current scope.</p>
          ) : (
            <div className="ad-table">
              <table>
                <thead>
                  <tr>
                    <th>Grievance ID</th>
                    <th>Department</th>
                    <th>Sensitive</th>
                    <th>Identity Hiding</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {sensitiveGrievances.map((g) => (
                    <tr key={String(g.grievance_id)}>
                      <td>{String(g.grievance_id)}</td>
                      <td>{deptName(g.department_id)}</td>
                      <td>
                        <span className="ad-badge ad-badge-danger">
                          {g.policy_sensitive ? 'SENSITIVE' : 'STANDARD'}
                        </span>
                      </td>
                      <td>{g.policy_identity_hiding ? 'Masked' : 'No'}</td>
                      <td>{safeText(g.status)}</td>
                      <td>
                        <button type="button" onClick={() => onSelectGrievance(String(g.grievance_id))}>
                          Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {!loading && tab === 'search' && (
        <div className="ad-card">
          <h2>Global Search & Filters</h2>
          <div className="ad-form">
            <input
              placeholder="Grievance ID or keyword"
              value={searchId}
              onChange={(e) => {
                setSearchId(e.target.value)
                setSearchPage(0)
              }}
            />
            <select aria-label="Filter department" value={searchDept} onChange={(e) => setSearchDept(e.target.value)}>
              <option value="">All departments</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>
                  {String(d.department_name ?? d.name ?? d.department_id)}
                </option>
              ))}
            </select>
            <select aria-label="Filter category" value={searchCategory} onChange={(e) => setSearchCategory(e.target.value)}>
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={String(c.category_id)} value={String(c.category_id)}>
                  {String(c.category ?? c.category_id)}
                </option>
              ))}
            </select>
            <select aria-label="Filter status" value={searchStatus} onChange={(e) => setSearchStatus(e.target.value)}>
              <option value="">All statuses</option>
              {['SUBMITTED', 'UNDER_HUMAN_REVIEW', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'DISPUTED', 'REOPENED', 'CLOSED', 'REJECTED'].map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select aria-label="Filter priority" value={searchPriority} onChange={(e) => setSearchPriority(e.target.value)}>
              <option value="">All priorities</option>
              {['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'].map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter sensitive"
              value={searchSensitive}
              onChange={(e) => setSearchSensitive(e.target.value as '' | 'true' | 'false')}
            >
              <option value="">Sensitive: Any</option>
              <option value="true">Sensitive Only</option>
              <option value="false">Non-Sensitive Only</option>
            </select>
            <select aria-label="Filter officer" value={searchOfficer} onChange={(e) => setSearchOfficer(e.target.value)}>
              <option value="">All officers</option>
              {users
                .filter((u) => u.role === 'OFFICER')
                .map((u) => (
                  <option key={String(u.user_id)} value={String(u.user_id)}>
                    {String(u.full_name ?? u.email)}
                  </option>
                ))}
            </select>
            <input type="date" aria-label="From date" value={searchFrom} onChange={(e) => setSearchFrom(e.target.value)} />
            <input type="date" aria-label="To date" value={searchTo} onChange={(e) => setSearchTo(e.target.value)} />
            <button
              type="button"
              onClick={() => {
                setSearchId('')
                setSearchDept('')
                setSearchCategory('')
                setSearchStatus('')
                setSearchPriority('')
                setSearchSensitive('')
                setSearchOfficer('')
                setSearchFrom('')
                setSearchTo('')
                setSearchPage(0)
              }}
            >
              Clear
            </button>
          </div>
          <div className="ad-table">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Title</th>
                  <th>Department</th>
                  <th>Priority</th>
                  <th>Status</th>
                  <th>Sensitive</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {pagedSearch.map((g) => (
                  <tr key={String(g.grievance_id)}>
                    <td>{String(g.grievance_id).slice(0, 12)}…</td>
                    <td>{safeText(g.title)}</td>
                    <td>{deptName(g.department_id)}</td>
                    <td>{safeText(g.priority)}</td>
                    <td>{safeText(g.status)}</td>
                    <td>{g.policy_sensitive ? 'Yes' : 'No'}</td>
                    <td>
                      <button type="button" onClick={() => onSelectGrievance(String(g.grievance_id))}>
                        Open
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="ad-bar" style={{ marginTop: '0.75rem' }}>
            <button type="button" disabled={searchPage === 0} onClick={() => setSearchPage((p) => p - 1)}>
              Previous
            </button>
            <span className="ad-note">
              Page {searchPage + 1} of {Math.max(1, Math.ceil(filteredSearch.length / pageSize))}
            </span>
            <button
              type="button"
              disabled={(searchPage + 1) * pageSize >= filteredSearch.length}
              onClick={() => setSearchPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  )
}