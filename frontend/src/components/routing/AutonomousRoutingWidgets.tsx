import { useCallback, useEffect, useState } from 'react'
import {
  fetchAssignmentExceptions,
  fetchGrievanceRoutingDecision,
  fetchRoutingConfig,
  fetchWardRadar,
  retryAssignmentException,
  simulateAutonomousRouting,
  updateCrossDepartmentTask,
  updateRoutingConfig,
  type AssignmentDecisionItem,
  type AssignmentExceptionItem,
  type CrossDepartmentTaskItem,
  type RoutingConfigItem,
  type WardRadarResponse,
} from '../../api/routingClient.ts'

export function GrievanceRoutingInspector({
  token,
  grievanceId,
  canSimulate = false,
  onChanged,
}: {
  token: string
  grievanceId: string
  canSimulate?: boolean
  onChanged?: () => void
}) {
  const [decision, setDecision] = useState<AssignmentDecisionItem | null>(null)
  const [subtasks, setSubtasks] = useState<CrossDepartmentTaskItem[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const load = useCallback(async () => {
    setErr('')
    try {
      const res = await fetchGrievanceRoutingDecision(token, grievanceId)
      setDecision(res.decision)
      setSubtasks(res.cross_department_tasks ?? [])
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Failed to load routing trace.')
    } finally {
      setLoading(false)
    }
  }, [token, grievanceId])

  useEffect(() => {
    let active = true
    fetchGrievanceRoutingDecision(token, grievanceId)
      .then((res) => {
        if (!active) return
        setDecision(res.decision)
        setSubtasks(Array.isArray(res.cross_department_tasks) ? res.cross_department_tasks : [])
        setErr('')
      })
      .catch((ex: unknown) => {
        if (!active) return
        setErr(ex instanceof Error ? ex.message : 'Failed to load routing trace.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [token, grievanceId])

  async function handleSimulate() {
    setBusy(true)
    setErr('')
    try {
      const res = await simulateAutonomousRouting(token, grievanceId)
      setDecision(res.decision)
      await load()
      onChanged?.()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Pipeline simulation failed.')
    } finally {
      setBusy(false)
    }
  }

  async function handleSubtaskStatus(subtaskId: string, nextStatus: 'ACKNOWLEDGED' | 'RESOLVED') {
    setBusy(true)
    try {
      await updateCrossDepartmentTask(token, subtaskId, nextStatus)
      await load()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Could not update sub-task.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ marginTop: '1rem', borderTop: '1px solid #e5e7eb', paddingTop: '0.85rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
        <h4 style={{ margin: 0 }}>AI_SYSTEM Pipeline &amp; &ldquo;Why This Officer?&rdquo;</h4>
        {canSimulate && (
          <button
            type="button"
            className="ad-btn-primary"
            disabled={busy}
            onClick={() => void handleSimulate()}
          >
            {busy ? 'Running…' : decision ? 'Replay Pipeline' : 'Run Auto-Assign Pipeline'}
          </button>
        )}
      </div>

      {err && <div className="ad-error" style={{ marginTop: '0.5rem' }}>{err}</div>}
      {loading && <p className="ad-note">Loading pipeline trace…</p>}

      {!loading && !decision && (
        <p className="ad-note" style={{ marginTop: '0.5rem' }}>
          No AI_SYSTEM routing decision recorded yet for this grievance.
        </p>
      )}

      {decision && (
        <>
          {/* Winning Addition #4: Live Pipeline Stepper */}
          <div style={{ marginTop: '0.65rem' }}>
            <div className="ad-note" style={{ fontWeight: 600, marginBottom: '0.35rem' }}>
              Live Pipeline Stepper ({decision.model_or_provider} · conf {(decision.classification_confidence * 100).toFixed(0)}%)
            </div>
            <div style={{ display: 'grid', gap: '0.35rem' }}>
              {decision.pipeline_trace.map((step, idx) => (
                <div
                  key={`${step.stage}-${idx}`}
                  style={{
                    border: '1px solid #e5e7eb',
                    borderRadius: '6px',
                    padding: '0.4rem 0.6rem',
                    fontSize: '0.78rem',
                    background: '#fff',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 600 }}>
                    <span>
                      {idx + 1}. {step.stage}
                    </span>
                    <span>
                      {step.status} · {step.duration_ms}ms
                    </span>
                  </div>
                  <div style={{ color: '#525252', marginTop: '0.15rem' }}>{step.detail}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Winning Addition #1: Visual "Why This Officer?" Score Card */}
          <div style={{ marginTop: '0.85rem' }}>
            <div className="ad-note" style={{ fontWeight: 600, marginBottom: '0.25rem' }}>
              Why This Officer? ({decision.execution_result})
            </div>
            <p className="ad-note" style={{ margin: '0 0 0.5rem 0' }}>{decision.explanation}</p>

            {decision.eligible_candidates.length > 0 && (
              <div className="ad-table">
                <table>
                  <thead>
                    <tr>
                      <th>Officer</th>
                      <th>Score</th>
                      <th>Load</th>
                      <th>SLA</th>
                      <th>Exp</th>
                      <th>Area</th>
                    </tr>
                  </thead>
                  <tbody>
                    {decision.eligible_candidates.map((c) => {
                      const isWinner = c.user_id === decision.selected_officer_user_id
                      return (
                        <tr key={c.user_id} style={isWinner ? { fontWeight: 600, background: '#f5f5f5' } : undefined}>
                          <td>
                            {c.full_name} {isWinner ? '★' : ''}
                          </td>
                          <td>{c.total_score.toFixed(3)}</td>
                          <td>{c.breakdown.workload_score.toFixed(2)}</td>
                          <td>{c.breakdown.sla_score.toFixed(2)}</td>
                          <td>{c.breakdown.expertise_score.toFixed(2)}</td>
                          <td>{c.breakdown.jurisdiction_score.toFixed(2)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {decision.ineligible_candidates.length > 0 && (
              <div style={{ marginTop: '0.5rem' }}>
                <div className="ad-note" style={{ fontWeight: 600 }}>Excluded Officers:</div>
                <ul style={{ margin: '0.25rem 0 0 1rem', padding: 0, fontSize: '0.78rem', color: '#525252' }}>
                  {decision.ineligible_candidates.map((ic) => (
                    <li key={ic.user_id}>
                      {ic.full_name}: {ic.reasons.join(', ')}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </>
      )}

      {/* Winning Addition #2: Cross-Department Sub-Tasking */}
      {subtasks.length > 0 && (
        <div style={{ marginTop: '0.85rem' }}>
          <div className="ad-note" style={{ fontWeight: 600, marginBottom: '0.3rem' }}>
            Linked Cross-Department Coordination Tasks
          </div>
          {subtasks.map((st) => (
            <div
              key={st.subtask_id}
              style={{
                border: '1px solid #d4d4d8',
                borderRadius: '6px',
                padding: '0.45rem 0.6rem',
                marginBottom: '0.35rem',
                fontSize: '0.78rem',
              }}
            >
              <div>
                <strong>{st.primary_department_id} → {st.secondary_department_id}</strong> · Status: {st.status}
              </div>
              <div style={{ color: '#525252', margin: '0.2rem 0' }}>{st.issue_summary}</div>
              {st.readiness === 'BLOCKED' && (
                <div style={{ fontWeight: 600 }}>
                  Waiting for an earlier department step to finish.
                </div>
              )}
              {st.status !== 'RESOLVED' && (
                <div style={{ display: 'flex', gap: '0.4rem', marginTop: '0.25rem' }}>
                  {st.status === 'OPEN' && (
                    <button
                      type="button"
                      disabled={busy || st.readiness === 'BLOCKED'}
                      onClick={() => void handleSubtaskStatus(st.subtask_id, 'ACKNOWLEDGED')}
                    >
                      Acknowledge
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy || st.readiness === 'BLOCKED'}
                    onClick={() => void handleSubtaskStatus(st.subtask_id, 'RESOLVED')}
                  >
                    Mark Resolved
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function WardHotspotAndExceptionsPanel({
  token,
  onSelectGrievance,
  onRefreshParent,
}: {
  token: string
  onSelectGrievance: (grievanceId: string) => void
  onRefreshParent: () => void
}) {
  const [radar, setRadar] = useState<WardRadarResponse | null>(null)
  const [exceptions, setExceptions] = useState<AssignmentExceptionItem[]>([])
  const [config, setConfig] = useState<RoutingConfigItem | null>(null)
  const [busyId, setBusyId] = useState('')
  const [msg, setMsg] = useState('')

  const loadAll = useCallback(async () => {
    try {
      const [r, ex, cfg] = await Promise.all([
        fetchWardRadar(token),
        fetchAssignmentExceptions(token, 'OPEN'),
        fetchRoutingConfig(token),
      ])
      setRadar(r)
      setExceptions(ex.items ?? [])
      setConfig(cfg)
    } catch {
      /* non-fatal */
    }
  }, [token])

  useEffect(() => {
    let active = true
    Promise.all([
      fetchWardRadar(token),
      fetchAssignmentExceptions(token, 'OPEN'),
      fetchRoutingConfig(token),
    ])
      .then(([r, ex, cfg]) => {
        if (!active) return
        setRadar(r)
        setExceptions(Array.isArray(ex.items) ? ex.items : [])
        setConfig(cfg)
      })
      .catch(() => {
        /* non-fatal */
      })
    return () => {
      active = false
    }
  }, [token])

  async function handleRetry(exceptionId: string) {
    setBusyId(exceptionId)
    setMsg('')
    try {
      const res = await retryAssignmentException(token, exceptionId)
      setMsg(`Retry result: ${res.decision.execution_result} — ${res.decision.explanation}`)
      await loadAll()
      onRefreshParent()
    } catch (ex) {
      setMsg(ex instanceof Error ? ex.message : 'Retry failed.')
    } finally {
      setBusyId('')
    }
  }

  async function toggleAutoAssign() {
    if (!config) return
    try {
      const updated = await updateRoutingConfig(token, {
        auto_assignment_enabled: !config.auto_assignment_enabled,
      })
      setConfig(updated)
      setMsg(`Autonomous assignment ${updated.auto_assignment_enabled ? 'ENABLED' : 'DISABLED'}.`)
    } catch (ex) {
      setMsg(ex instanceof Error ? ex.message : 'Config update failed.')
    }
  }

  return (
    <div style={{ display: 'grid', gap: '1rem', marginTop: '1rem' }}>
      {/* Winning Addition #3: Live Ward Hotspot & Bottleneck Radar */}
      <div className="ad-card">
        <div className="ad-bar" style={{ justifyContent: 'space-between', marginBottom: '0.5rem' }}>
          <h3 style={{ margin: 0 }}>Live Ward Hotspot &amp; Bottleneck Radar</h3>
          {config && (
            <button type="button" onClick={() => void toggleAutoAssign()}>
              AI Auto-Assign: {config.auto_assignment_enabled ? 'ON' : 'OFF'}
            </button>
          )}
        </div>
        {msg && <div className="ad-note" style={{ marginBottom: '0.5rem', fontWeight: 600 }}>{msg}</div>}

        {radar && (() => {
          const hotspots = Array.isArray(radar.hotspots) ? radar.hotspots : []
          const officerWorkloads = Array.isArray(radar.officer_workloads) ? radar.officer_workloads : []
          return (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '0.85rem' }}>
              <div>
                <div className="ad-note" style={{ fontWeight: 600, marginBottom: '0.35rem' }}>
                  Geographic Clusters
                </div>
                {hotspots.length === 0 ? (
                  <p className="ad-note">No clusters recorded.</p>
                ) : (
                  <div className="ad-table">
                    <table>
                      <thead>
                        <tr>
                          <th>Area</th>
                          <th>Active</th>
                          <th>High/Crit</th>
                        </tr>
                      </thead>
                      <tbody>
                        {hotspots.slice(0, 6).map((h) => (
                          <tr key={`${h.taluka}-${h.locality}`}>
                            <td>{h.locality} ({h.taluka}) {h.is_hotspot ? '●' : ''}</td>
                            <td>{h.active_count}</td>
                            <td>{h.high_critical_count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div>
                <div className="ad-note" style={{ fontWeight: 600, marginBottom: '0.35rem' }}>
                  Officer Workload Overview
                </div>
                {officerWorkloads.length === 0 ? (
                  <p className="ad-note">No active officers provisioned.</p>
                ) : (
                  <div className="ad-table">
                    <table>
                      <thead>
                        <tr>
                          <th>Officer</th>
                          <th>Dept</th>
                          <th>Active</th>
                          <th>SLA Risk</th>
                        </tr>
                      </thead>
                      <tbody>
                        {officerWorkloads.slice(0, 6).map((o) => (
                          <tr key={o.user_id}>
                            <td>{o.full_name}</td>
                            <td>{o.department_id}</td>
                            <td>{o.active_count}</td>
                            <td>{o.sla_risk_count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )
        })()}
      </div>

      {/* Assignment Exceptions Queue */}
      {exceptions.length > 0 && (
        <div className="ad-card">
          <h3 style={{ marginTop: 0 }}>Open Assignment Exceptions ({exceptions.length})</h3>
          <div className="ad-table">
            <table>
              <thead>
                <tr>
                  <th>Grievance</th>
                  <th>Dept</th>
                  <th>Reason</th>
                  <th>Retries</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {exceptions.map((e) => (
                  <tr key={e.exception_id}>
                    <td>
                      <button type="button" onClick={() => onSelectGrievance(e.grievance_id)}>
                        {e.grievance_id.slice(0, 10)}…
                      </button>
                    </td>
                    <td>{e.department_id}</td>
                    <td>{e.reason_code}</td>
                    <td>{e.retry_count}</td>
                    <td>
                      <button
                        type="button"
                        className="ad-btn-primary"
                        disabled={busyId === e.exception_id}
                        onClick={() => void handleRetry(e.exception_id)}
                      >
                        {busyId === e.exception_id ? 'Retrying…' : 'Retry Auto-Assign'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
