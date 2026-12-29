import { useCallback, useEffect, useState } from 'react'
import { getAuditLogDetail, listAuditLogs, type Row } from '../../api/adminClient.ts'
import { fetchAutomationHistory } from '../../api/operationsClient.ts'
import { formatIsoDate, isSensitiveField, safeText } from './adminUtils.ts'

interface AdminSecurityAuditSectionProps {
  token: string
  refreshSignal?: string
  grievances: Row[]
  globalQuery: string
}

type SecurityTab = 'audit' | 'ai_actor' | 'security' | 'webhooks'

export function AdminSecurityAuditSection({
  token,
  grievances,
  globalQuery,
}: AdminSecurityAuditSectionProps) {
  const [tab, setTab] = useState<SecurityTab>('audit')
  const [items, setItems] = useState<Row[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(0)
  const pageSize = 25

  const [actionFilter, setActionFilter] = useState('')
  const [actorFilter, setActorFilter] = useState('')
  const [outcomeFilter, setOutcomeFilter] = useState('')
  const [fromAt, setFromAt] = useState('')
  const [toAt, setToAt] = useState('')
  const [detail, setDetail] = useState<Row | null>(null)

  const [autoGid, setAutoGid] = useState(grievances[0] ? String(grievances[0].grievance_id) : '')
  const [autoHistory, setAutoHistory] = useState<Row[]>([])
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setErr('')
    try {
      const params: Record<string, string | number | undefined> = {
        limit: pageSize,
        offset: page * pageSize,
      }
      if (tab === 'ai_actor') params.actor_type = 'AI_SYSTEM'
      else if (actorFilter) params.actor_type = actorFilter

      if (tab === 'security') {
        if (outcomeFilter) params.outcome = outcomeFilter
      } else if (outcomeFilter) {
        params.outcome = outcomeFilter
      }

      if (actionFilter) params.action = actionFilter
      if (fromAt) params.from_at = `${fromAt}T00:00:00Z`
      if (toAt) params.to_at = `${toAt}T23:59:59Z`

      const res = await listAuditLogs(token, params)
      let rows = res.items
      if (tab === 'security') {
        rows = rows.filter(
          (r) =>
            String(r.outcome) === 'DENIED' ||
            String(r.outcome) === 'FAILURE' ||
            String(r.action).includes('AUTH') ||
            String(r.action).includes('ADMIN_USER') ||
            String(r.retention_class) === 'PROTECTED',
        )
      } else if (tab === 'webhooks') {
        rows = rows.filter(
          (r) =>
            String(r.action).includes('ESCALATION') ||
            String(r.action).includes('AUTOMATION') ||
            String(r.action).includes('COMMUNICATION'),
        )
      }
      setItems(rows)
      setTotal(res.total)
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Could not load audit logs.')
    } finally {
      setLoading(false)
    }
  }, [token, tab, page, actionFilter, actorFilter, outcomeFilter, fromAt, toAt])

  useEffect(() => {
    void Promise.resolve().then(() => load())
  }, [load])

  useEffect(() => {
    if (tab === 'webhooks' && autoGid) {
      void fetchAutomationHistory(token, autoGid)
        .then((res) => setAutoHistory((res.events ?? []) as unknown as Row[]))
        .catch(() => setAutoHistory([]))
    }
  }, [token, tab, autoGid])

  const shown = items.filter(
    (r) => !globalQuery || JSON.stringify(r).toLowerCase().includes(globalQuery.toLowerCase()),
  )

  return (
    <div>
      <div className="ad-subtabs" role="tablist" aria-label="Security & Audit tabs">
        {(
          [
            ['audit', 'Audit Log Viewer (F25)'],
            ['ai_actor', 'AI_SYSTEM Actor Trace (F26)'],
            ['security', 'Security & Access Monitoring (F27)'],
            ['webhooks', 'Webhook & Action Execution (F28)'],
          ] as [SecurityTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => {
              setTab(id)
              setPage(0)
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {err && <div className="ad-error" role="alert">{err}</div>}

      <div className="ad-card">
        <div className="ad-form">
          {tab !== 'ai_actor' && (
            <select aria-label="Filter actor type" value={actorFilter} onChange={(e) => { setActorFilter(e.target.value); setPage(0) }}>
              <option value="">All actors</option>
              <option value="CITIZEN">CITIZEN</option>
              <option value="OFFICER">OFFICER</option>
              <option value="ADMIN">ADMIN</option>
              <option value="AI_SYSTEM">AI_SYSTEM</option>
              <option value="SYSTEM">SYSTEM</option>
              <option value="ANONYMOUS">ANONYMOUS</option>
            </select>
          )}
          <select aria-label="Filter outcome" value={outcomeFilter} onChange={(e) => { setOutcomeFilter(e.target.value); setPage(0) }}>
            <option value="">All outcomes</option>
            <option value="SUCCESS">SUCCESS</option>
            <option value="FAILURE">FAILURE</option>
            <option value="DENIED">DENIED</option>
          </select>
          <input aria-label="Filter action" placeholder="Action (e.g. AUTH_LOGIN)" value={actionFilter} onChange={(e) => { setActionFilter(e.target.value); setPage(0) }} />
          <input type="date" aria-label="Audit from date" value={fromAt} onChange={(e) => { setFromAt(e.target.value); setPage(0) }} />
          <input type="date" aria-label="Audit to date" value={toAt} onChange={(e) => { setToAt(e.target.value); setPage(0) }} />
          <button type="button" onClick={() => void load()}>Refresh</button>
        </div>

        {tab === 'webhooks' && grievances.length > 0 && (
          <div className="ad-bar">
            <label className="ad-note">
              Automation Execution History for Grievance:{' '}
              <select aria-label="Select grievance for automation history" value={autoGid} onChange={(e) => setAutoGid(e.target.value)}>
                {grievances.map((g) => (
                  <option key={String(g.grievance_id)} value={String(g.grievance_id)}>
                    {String(g.grievance_id).slice(0, 10)}… — {safeText(g.title)}
                  </option>
                ))}
              </select>
            </label>
            <span className="ad-note">({autoHistory.length} automation execution event(s))</span>
          </div>
        )}

        {loading ? (
          <div className="ad-skeleton" />
        ) : shown.length === 0 ? (
          <p className="ad-note">No audit or execution records match the current filters.</p>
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
                  <th>Model / Agent</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={String(r.audit_id)}>
                    <td>{formatIsoDate(r.created_at)}</td>
                    <td>{safeText(r.actor_type)}</td>
                    <td><span className="ad-badge">{safeText(r.action)}</span></td>
                    <td>{safeText(r.resource_type)} {r.resource_id ? `(${String(r.resource_id).slice(0, 8)}…)` : ''}</td>
                    <td>
                      <span className={`ad-badge ${r.outcome === 'DENIED' || r.outcome === 'FAILURE' ? 'ad-badge-danger' : ''}`}>
                        {safeText(r.outcome)}
                      </span>
                    </td>
                    <td>{safeText(r.model_name ?? r.agent_name)}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => {
                          void getAuditLogDetail(token, String(r.audit_id))
                            .then(setDetail)
                            .catch((e) => setErr(e instanceof Error ? e.message : 'Could not inspect audit log.'))
                        }}
                      >
                        Detail
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="ad-bar" style={{ marginTop: '0.75rem' }}>
          <button type="button" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</button>
          <span className="ad-note">Page {page + 1} · Total {total}</span>
          <button type="button" disabled={(page + 1) * pageSize >= total} onClick={() => setPage((p) => p + 1)}>Next</button>
        </div>
      </div>

      {detail && (
        <div className="ad-drawer" role="dialog" aria-label="Audit record detail">
          <button type="button" onClick={() => setDetail(null)}>Close</button>
          <h3 style={{ marginTop: '0.85rem' }}>{safeText(detail.action)}</h3>
          <dl>
            {Object.entries(detail)
              .filter(([k]) => !isSensitiveField(k))
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{k.replaceAll('_', ' ')}</dt>
                  <dd>{safeText(v)}</dd>
                </div>
              ))}
          </dl>
        </div>
      )}
    </div>
  )
}
