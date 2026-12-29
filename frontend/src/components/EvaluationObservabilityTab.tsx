import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import {
  fetchEvaluationReport,
  fetchEvaluationRuns,
  fetchObservabilitySummary,
  startEvaluationRun,
} from '../api/operationsClient'
import type {
  EvalMetricStatus,
  EvalMode,
  EvaluationRunReport,
  EvaluationRunSummary,
  ObservabilitySummaryResponse,
} from '../types/operations'

interface EvaluationObservabilityTabProps {
  token: string
  role: 'OFFICER' | 'ADMIN'
}

const STATUS_BADGE: Record<EvalMetricStatus, { bg: string; fg: string }> = {
  PASS: { bg: '#E6F4F1', fg: '#0F5C5C' },
  WARN: { bg: '#FDF3E1', fg: '#8A5A00' },
  FAIL: { bg: '#FBEAE8', fg: '#A12622' },
  NOT_EVALUATED: { bg: '#EFECE6', fg: '#4A5568' },
}

export function EvaluationObservabilityTab({
  token,
  role,
}: EvaluationObservabilityTabProps) {
  const { t } = useTranslation(['ai', 'common'])
  const [runs, setRuns] = useState<EvaluationRunSummary[]>([])
  const [selectedReport, setSelectedReport] = useState<EvaluationRunReport | null>(null)
  const [obsSummary, setObsSummary] = useState<ObservabilitySummaryResponse | null>(null)
  const [mode, setMode] = useState<EvalMode>('mock')
  const [maxCases, setMaxCases] = useState<number>(15)
  const [baselineRunId, setBaselineRunId] = useState<string>('')
  const [loading, setLoading] = useState<boolean>(true)
  const [running, setRunning] = useState<boolean>(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const [runsList, summary] = await Promise.all([
          fetchEvaluationRuns(token),
          fetchObservabilitySummary(token),
        ])
        if (cancelled) return
        setRuns(runsList)
        setObsSummary(summary)
        if (runsList.length > 0) {
          const latest = await fetchEvaluationReport(token, runsList[0].run_id)
          if (!cancelled) {
            setSelectedReport(latest)
          }
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load evaluation data.')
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

  const handleRunEvaluation = async () => {
    setRunning(true)
    setError(null)
    try {
      const report = await startEvaluationRun(token, {
        mode,
        max_cases: maxCases,
        baseline_run_id: baselineRunId || null,
      })
      setSelectedReport(report)
      const [runsList, summary] = await Promise.all([
        fetchEvaluationRuns(token),
        fetchObservabilitySummary(token),
      ])
      setRuns(runsList)
      setObsSummary(summary)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Evaluation run failed.')
    } finally {
      setRunning(false)
    }
  }

  const handleSelectRun = async (runId: string) => {
    setError(null)
    try {
      const report = await fetchEvaluationReport(token, runId)
      setSelectedReport(report)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load run details.')
    }
  }

  const formatValue = (value: number | null) =>
    value === null ? 'N/A' : `${Math.round(value * 100)}%`

  return (
    <section
      className="card"
      aria-labelledby="eval-heading"
      style={{ backgroundColor: '#FFFFFF', borderColor: '#E4DFD6', color: '#1C2430' }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          flexWrap: 'wrap',
          gap: '1rem',
          marginBottom: '1rem',
        }}
      >
        <div>
          <h2 id="eval-heading" style={{ margin: 0, color: '#1C2430' }}>
            AI Evaluation &amp; Observability
          </h2>
          <p className="muted small" style={{ marginTop: '0.25rem' }}>
            Synthetic benchmark evaluation and privacy-safe stage telemetry. No citizen PII is
            logged or exported.
          </p>
        </div>

        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <label className="small" htmlFor="eval-mode-select">
            Mode:
          </label>
          <select
            id="eval-mode-select"
            value={mode}
            onChange={(e) => {
              const nextMode = e.target.value as EvalMode
              setMode(nextMode)
              setMaxCases(nextMode === 'gemini' ? 3 : 15)
            }}
            style={{ padding: '0.35rem 0.5rem', borderRadius: '6px', border: '1px solid #E4DFD6' }}
          >
            <option value="mock">Deterministic Mock (15 cases)</option>
            {role === 'ADMIN' && (
              <option value="gemini">Live Gemini Smoke (max 3 cases)</option>
            )}
          </select>

          <select
            aria-label="Baseline run for comparison"
            value={baselineRunId}
            onChange={(e) => setBaselineRunId(e.target.value)}
            style={{ padding: '0.35rem 0.5rem', borderRadius: '6px', border: '1px solid #E4DFD6' }}
          >
            <option value="">Auto baseline (latest compatible)</option>
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.run_id.slice(0, 8)} ({r.provider}/{r.mode})
              </option>
            ))}
          </select>

          <button
            type="button"
            className="btn primary"
            disabled={running}
            onClick={handleRunEvaluation}
            style={{ backgroundColor: '#0F5C5C', borderColor: '#0F5C5C', color: '#FFFFFF' }}
          >
            {running ? 'Running Evaluation…' : 'Run Evaluation'}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert error" role="alert" style={{ marginBottom: '1rem' }}>
          {error}
        </div>
      )}

      {loading && !obsSummary ? (
        <p className="muted">Loading evaluation runs and observability summary…</p>
      ) : (
        <>
          {obsSummary && (
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                gap: '0.75rem',
                marginBottom: '1.25rem',
                padding: '0.85rem',
                backgroundColor: '#FAF8F4',
                borderRadius: '8px',
                border: '1px solid #E4DFD6',
              }}
            >
              <div>
                <div className="small muted">Langfuse Sink</div>
                <div style={{ fontWeight: 600 }}>
                  {obsSummary.langfuse_enabled ? 'Enabled' : 'Disabled (Local Telemetry Active)'}
                </div>
              </div>
              <div>
                <div className="small muted">Workflow Runs</div>
                <div style={{ fontWeight: 600 }}>{obsSummary.total_workflow_runs}</div>
              </div>
              <div>
                <div className="small muted">Evaluation Runs</div>
                <div style={{ fontWeight: 600 }}>{obsSummary.total_eval_runs}</div>
              </div>
              <div>
                <div className="small muted">Human Gate Preservation</div>
                <div style={{ fontWeight: 600 }}>
                  {formatValue(obsSummary.workflow_quality.human_gate_preservation_rate)}
                </div>
              </div>
            </div>
          )}

          {selectedReport && (
            <div style={{ marginBottom: '1.5rem' }}>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '0.5rem',
                  marginBottom: '0.75rem',
                }}
              >
                <h3 style={{ margin: 0 }}>
                  Run {selectedReport.run_id.slice(0, 8)} — {selectedReport.provider} /{' '}
                  {selectedReport.model_name}
                </h3>
                <span className="small muted">
                  Dataset {selectedReport.dataset_version} · {selectedReport.passed_count}/
                  {selectedReport.total_cases} passed
                  {selectedReport.failed_count > 0 ? `, ${selectedReport.failed_count} failed` : ''}
                  {selectedReport.warning_count > 0 ? `, ${selectedReport.warning_count} warn` : ''}
                </span>
              </div>

              {selectedReport.comparison.regression_detected && (
                <div className="alert error" role="alert" style={{ marginBottom: '0.75rem' }}>
                  Regression detected vs baseline{' '}
                  {selectedReport.comparison.baseline_run_id?.slice(0, 8)}:{' '}
                  {selectedReport.comparison.regressed_metrics.join(', ')}
                </div>
              )}

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))',
                  gap: '0.75rem',
                  marginBottom: '1rem',
                }}
              >
                {[...selectedReport.recommendation_metrics, ...selectedReport.rag_metrics].map(
                  (m) => {
                    const palette = STATUS_BADGE[m.status]
                    return (
                      <div
                        key={m.name}
                        style={{
                          padding: '0.75rem',
                          borderRadius: '8px',
                          border: '1px solid #E4DFD6',
                          backgroundColor: '#FAF8F4',
                        }}
                      >
                        <div
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            marginBottom: '0.25rem',
                          }}
                        >
                          <strong style={{ fontSize: '0.88rem' }}>{m.name}</strong>
                          <span
                            style={{
                              fontSize: '0.75rem',
                              fontWeight: 600,
                              padding: '0.15rem 0.45rem',
                              borderRadius: '999px',
                              backgroundColor: palette.bg,
                              color: palette.fg,
                            }}
                          >
                            {m.status}
                          </span>
                        </div>
                        <div style={{ fontSize: '1.25rem', fontWeight: 700, color: '#0F5C5C' }}>
                          {formatValue(m.value)}
                        </div>
                        <div className="small muted">{m.definition}</div>
                      </div>
                    )
                  },
                )}
              </div>

              {selectedReport.limitations.length > 0 && (
                <div
                  style={{
                    padding: '0.65rem 0.85rem',
                    borderRadius: '6px',
                    backgroundColor: '#FAF8F4',
                    border: '1px solid #E4DFD6',
                    marginBottom: '1rem',
                  }}
                >
                  <strong className="small">Scope &amp; Limitations:</strong>
                  <ul className="small muted" style={{ margin: '0.35rem 0 0 1.2rem' }}>
                    {selectedReport.limitations.map((lim, idx) => (
                      <li key={idx}>{lim}</li>
                    ))}
                  </ul>
                </div>
              )}

              <h4 style={{ marginBottom: '0.5rem' }}>{t('ai:evalPerCase')}</h4>
              <div style={{ overflowX: 'auto' }}>
                <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Scenario</th>
                      <th>Lang</th>
                      <th>Status</th>
                      <th>Schema</th>
                      <th>Citations</th>
                      <th>Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedReport.case_results.map((c) => {
                      const palette = STATUS_BADGE[c.status]
                      return (
                        <tr key={c.case_id}>
                          <td>{c.case_id}</td>
                          <td>{c.scenario_type}</td>
                          <td>{c.language}</td>
                          <td>
                            <span
                              style={{
                                fontSize: '0.75rem',
                                fontWeight: 600,
                                padding: '0.1rem 0.4rem',
                                borderRadius: '999px',
                                backgroundColor: palette.bg,
                                color: palette.fg,
                              }}
                            >
                              {c.status}
                            </span>
                          </td>
                          <td>{c.schema_valid ? 'Valid' : 'Invalid'}</td>
                          <td>{c.citation_valid ? 'Grounded' : 'Check'}</td>
                          <td>{c.latency_ms} ms</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {runs.length > 0 && (
            <div style={{ marginBottom: '1.25rem' }}>
              <h4 style={{ marginBottom: '0.5rem' }}>{t('ai:evalRunHistory')}</h4>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                {runs.map((r) => (
                  <button
                    key={r.run_id}
                    type="button"
                    className="btn secondary"
                    onClick={() => handleSelectRun(r.run_id)}
                    style={{
                      borderColor:
                        selectedReport?.run_id === r.run_id ? '#0F5C5C' : '#E4DFD6',
                    }}
                  >
                    {r.run_id.slice(0, 8)} · {r.provider} ({r.passed_count}/{r.total_cases})
                  </button>
                ))}
              </div>
            </div>
          )}

          {obsSummary && obsSummary.recent_stage_events.length > 0 && (
            <div>
              <h4 style={{ marginBottom: '0.5rem' }}>{t('ai:evalStageTelemetry')}</h4>
              <div style={{ overflowX: 'auto' }}>
                <table className="table" style={{ width: '100%', fontSize: '0.85rem' }}>
                  <thead>
                    <tr>
                      <th>Stage</th>
                      <th>Provider / Model</th>
                      <th>Status</th>
                      <th>Latency</th>
                      <th>Tokens</th>
                    </tr>
                  </thead>
                  <tbody>
                    {obsSummary.recent_stage_events.map((ev, idx) => (
                      <tr key={`${ev.trace_id}-${ev.stage_name}-${idx}`}>
                        <td>{ev.stage_name}</td>
                        <td>
                          {ev.provider} / {ev.model_name}
                        </td>
                        <td>{ev.status}</td>
                        <td>{ev.latency_ms} ms</td>
                        <td>{ev.total_tokens}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  )
}
