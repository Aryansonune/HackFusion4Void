import { useState } from 'react'
import type { Row } from '../../api/adminClient.ts'
import { startGrievanceWorkflow } from '../../api/operationsClient.ts'
import { formatIsoDate, safeText } from './adminUtils.ts'

interface LangGraphMonitorProps {
  token: string
  grievance: Row | undefined
  workflows: Row[]
  events: Row[]
  recommendations: Row[]
  auditLogs: Row[]
  busy: boolean
  onStarted: () => void
}

type NodeState = 'done' | 'running' | 'waiting' | 'failed' | 'skipped' | 'pending'

// Shown greyed-out only when nothing has run. Real runs are drawn from their own events.
const EXPECTED_STAGES = ['Intake', 'Classify', 'Duplicate check', 'Retrieval (RAG)', 'Recommend', 'Policy gate', 'Human review']

const STATE_LABEL: Record<NodeState, string> = {
  done: 'Done',
  running: 'Running',
  waiting: 'Waiting for human',
  failed: 'Failed',
  skipped: 'Skipped',
  pending: 'Pending',
}

function toState(status: unknown): NodeState {
  const s = String(status ?? '').toUpperCase()
  if (/FAIL|ERROR|REJECT|CANCEL/.test(s)) return 'failed'
  if (/WAIT|INTERRUPT|PAUSE|HUMAN|AWAIT/.test(s)) return 'waiting'
  if (/SKIP/.test(s)) return 'skipped'
  if (/COMPLETE|SUCCESS|DONE|APPROVED/.test(s)) return 'done'
  if (/RUN|START|PROGRESS/.test(s)) return 'running'
  return 'pending'
}

/** First line only, with secrets and contact details masked. */
function redact(value: unknown): string {
  const firstLine = String(value ?? '').split('\n')[0]
  return firstLine
    .replace(/\b[a-z][a-z0-9+.-]*:\/\/[^\s]+/gi, '[url]')
    .replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '[email]')
    .replace(/(?:\+91[\s-]?)?\b[6-9]\d{9}\b/g, '[phone]')
    .replace(/\b(bearer|api[_-]?key|token|password|secret)\b\s*[:=]?\s*\S+/gi, '$1 [hidden]')
    .slice(0, 200)
}

function buildNodes(events: Row[]) {
  const ordered = [...events].sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)))
  const byStage = new Map<string, Row[]>()
  for (const ev of ordered) {
    const name = String(ev.stage_name ?? 'Unnamed stage')
    byStage.set(name, [...(byStage.get(name) ?? []), ev])
  }
  return [...byStage.entries()].map(([name, list]) => {
    const last = list[list.length - 1]
    const ms = Date.parse(String(last.created_at)) - Date.parse(String(list[0].created_at))
    const facts = [
      list.length > 1 && ms >= 0 ? `Duration ${(ms / 1000).toFixed(1)}s` : '',
      last.model_name ? `Model ${String(last.model_name)}` : '',
      last.confidence != null ? `Confidence ${String(last.confidence)}` : '',
      last.retry_count != null ? `Retries ${String(last.retry_count)}` : '',
      last.fallback_used ? 'Fallback used' : '',
      last.reviewed_by ? `Reviewed by ${redact(last.reviewed_by)}` : '',
    ].filter(Boolean)
    return {
      name,
      state: toState(last.status),
      note: redact(last.detail_note ?? last.error_message),
      at: last.created_at,
      facts,
    }
  })
}

export function LangGraphMonitor({
  token,
  grievance,
  workflows,
  events,
  recommendations,
  auditLogs,
  busy,
  onStarted,
}: LangGraphMonitorProps) {
  const [confirming, setConfirming] = useState(false)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  const gid = grievance ? String(grievance.grievance_id) : ''
  const run = workflows[0]
  const isProtected = Boolean(grievance?.policy_sensitive) || Boolean(grievance?.policy_identity_hiding)
  const nodes = buildNodes(events)
  const outsideRuns = auditLogs.filter((a) => String(a.resource_id) === gid && String(a.action).startsWith('AI_')).length

  async function start() {
    setStarting(true)
    setError('')
    try {
      await startGrievanceWorkflow(token, gid)
      setConfirming(false)
      onStarted()
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : 'Could not start the workflow.')
    } finally {
      setStarting(false)
    }
  }

  if (busy && !run) return <div className="ad-skeleton" />

  if (!run) {
    return (
      <div>
        <ol className="ad-graph is-empty" aria-label="Expected pipeline">
          {EXPECTED_STAGES.map((name) => (
            <li key={name} className="ad-node is-pending">
              <strong>{name}</strong>
              <span className="ad-node-state">Not run</span>
            </li>
          ))}
        </ol>
        <p>
          <strong>Not analysed yet.</strong> <span className="ad-note">This is the expected pipeline, not a real run.</span>
        </p>
        {outsideRuns > 0 && (
          <p className="ad-note">
            The audit log has {outsideRuns} AI action(s) for this grievance that ran outside the LangGraph workflow.
          </p>
        )}
        {error && <div className="ad-error" role="alert">{error}</div>}
        {confirming ? (
          <div className="ad-bar">
            <span className="ad-note">Start a real workflow run for this grievance?</span>
            <button type="button" className="ad-btn-primary" disabled={starting} onClick={() => void start()}>
              {starting ? 'Starting…' : 'Confirm'}
            </button>
            <button type="button" onClick={() => setConfirming(false)}>Cancel</button>
          </div>
        ) : (
          <button type="button" className="ad-btn-primary" disabled={!gid} onClick={() => setConfirming(true)}>
            Run AI analysis
          </button>
        )}
      </div>
    )
  }

  return (
    <div>
      <p className="ad-note">
        Run {String(run.workflow_run_id).slice(0, 12)}… · <span className="ad-badge">{safeText(run.status)}</span> · Stage{' '}
        {safeText(run.current_stage)} · Pending gate {safeText(run.pending_gate)} · Started {formatIsoDate(run.started_at)} ·
        Updated {formatIsoDate(run.updated_at)}
      </p>
      {isProtected && <p className="ad-note">Protected case: stage summaries are hidden.</p>}
      {nodes.length === 0 ? (
        <p className="ad-note">No stage events recorded for this run.</p>
      ) : (
        <ol className="ad-graph" aria-label="Workflow stages">
          {nodes.map((n) => (
            <li key={n.name} className={`ad-node is-${n.state}`}>
              <strong>{n.name}</strong>
              <span className="ad-node-state">{STATE_LABEL[n.state]}</span>
              {n.facts.map((f) => <span key={f}>{f}</span>)}
              {!isProtected && n.note && <span>{n.note}</span>}
              <span>{formatIsoDate(n.at)}</span>
            </li>
          ))}
        </ol>
      )}
      {recommendations.length > 0 && (
        <div>
          <h3>Decision evidence</h3>
          {recommendations.map((r, i) => (
            <p key={String(r.recommendation_id ?? i)} className="ad-note">
              <span className="ad-badge">{safeText(r.status)}</span> Confidence {safeText(r.confidence)} · Sources:{' '}
              {Array.isArray(r.cited_chunk_ids) && r.cited_chunk_ids.length > 0 ? r.cited_chunk_ids.join(', ') : 'None'}
              {!isProtected && r.explanation ? ` · ${redact(r.explanation)}` : ''}
              {r.reviewed_by_user_id ? ` · Reviewed by ${String(r.reviewed_by_user_id).slice(0, 8)}…` : ''}
            </p>
          ))}
        </div>
      )}
    </div>
  )
}