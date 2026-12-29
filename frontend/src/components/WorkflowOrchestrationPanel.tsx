import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import { ApiClientError } from '../api/intakeClient.ts'
import {
  cancelWorkflowRun,
  fetchGrievanceWorkflows,
  fetchWorkflowHistory,
  resumeWorkflowRun,
  startGrievanceWorkflow,
} from '../api/operationsClient.ts'
import type {
  CommunicationLanguage,
  WorkflowHistoryResponse,
  WorkflowResumeAction,
  WorkflowRun,
} from '../types/operations.ts'
import type { CaseContextSummary } from './ResolutionRecommendationPanel.tsx'

interface WorkflowOrchestrationPanelProps {
  token: string
  role: 'OFFICER' | 'ADMIN'
  caseSummary: CaseContextSummary
  onClose: () => void
  onOpenRecommendation: (caseSummary: CaseContextSummary) => void
  onOpenCommunication: (caseSummary: CaseContextSummary) => void
}

const WORKFLOW_STAGES = [
  'INITIALIZE',
  'TRIAGE',
  'DUPLICATE_DETECTION',
  'KNOWLEDGE_RETRIEVAL',
  'INVESTIGATION_CONTEXT',
  'RECOMMENDATION',
  'COMMUNICATION_DRAFT',
  'COMPLETION',
] as const

const STAGE_LABEL: Record<string, string> = {
  INITIALIZE: 'Initialize & Validate',
  TRIAGE: 'AI Triage (Advisory)',
  DUPLICATE_DETECTION: 'Duplicate Scan',
  KNOWLEDGE_RETRIEVAL: 'Policy RAG Evidence',
  INVESTIGATION_CONTEXT: 'Investigation Context',
  RECOMMENDATION: 'Resolution Recommendation',
  COMMUNICATION_DRAFT: 'Citizen Draft',
  COMPLETION: 'Orchestration Complete',
}

function mapWorkflowError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return err.message
  }
  return 'Unexpected network error while communicating with workflow service.'
}

export function WorkflowOrchestrationPanel({
  token,
  role,
  caseSummary,
  onClose,
  onOpenRecommendation,
  onOpenCommunication,
}: WorkflowOrchestrationPanelProps) {
  const { t } = useTranslation(['ai', 'common'])
  const [runs, setRuns] = useState<WorkflowRun[]>([])
  const [activeRun, setActiveRun] = useState<WorkflowRun | null>(null)
  const [history, setHistory] = useState<WorkflowHistoryResponse | null>(null)
  const [language, setLanguage] = useState<CommunicationLanguage>('en')
  const [loading, setLoading] = useState(true)
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadWorkflows = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const list = await fetchGrievanceWorkflows(token, caseSummary.grievance_id)
      setRuns(list)
      const latest = list[0] ?? null
      setActiveRun(latest)
      if (latest) {
        const hist = await fetchWorkflowHistory(token, latest.workflow_run_id)
        setHistory(hist)
      } else {
        setHistory(null)
      }
    } catch (err) {
      setError(mapWorkflowError(err))
    } finally {
      setLoading(false)
    }
  }, [token, caseSummary.grievance_id])

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const list = await fetchGrievanceWorkflows(token, caseSummary.grievance_id)
        if (!active) return
        setRuns(list)
        const latest = list[0] ?? null
        setActiveRun(latest)
        if (latest) {
          const hist = await fetchWorkflowHistory(token, latest.workflow_run_id)
          if (!active) return
          setHistory(hist)
        } else {
          setHistory(null)
        }
      } catch (err) {
        if (!active) return
        setError(mapWorkflowError(err))
      } finally {
        if (active) {
          setLoading(false)
        }
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, caseSummary.grievance_id])

  async function handleStartWorkflow() {
    setBusyAction('start')
    setError(null)
    try {
      const created = await startGrievanceWorkflow(token, caseSummary.grievance_id, language)
      setActiveRun(created)
      setRuns((prev) => [created, ...prev.filter((r) => r.workflow_run_id !== created.workflow_run_id)])
      const hist = await fetchWorkflowHistory(token, created.workflow_run_id)
      setHistory(hist)
    } catch (err) {
      setError(mapWorkflowError(err))
    } finally {
      setBusyAction(null)
    }
  }

  async function handleResume(action: WorkflowResumeAction) {
    if (!activeRun) return
    setBusyAction('resume')
    setError(null)
    try {
      const updated = await resumeWorkflowRun(token, activeRun.workflow_run_id, action)
      setActiveRun(updated)
      setRuns((prev) =>
        prev.map((r) => (r.workflow_run_id === updated.workflow_run_id ? updated : r)),
      )
      const hist = await fetchWorkflowHistory(token, updated.workflow_run_id)
      setHistory(hist)
    } catch (err) {
      setError(mapWorkflowError(err))
    } finally {
      setBusyAction(null)
    }
  }

  async function handleCancel() {
    if (!activeRun) return
    setBusyAction('cancel')
    setError(null)
    try {
      const updated = await cancelWorkflowRun(
        token,
        activeRun.workflow_run_id,
        'Cancelled from Operations Workspace',
      )
      setActiveRun(updated)
      setRuns((prev) =>
        prev.map((r) => (r.workflow_run_id === updated.workflow_run_id ? updated : r)),
      )
      const hist = await fetchWorkflowHistory(token, updated.workflow_run_id)
      setHistory(hist)
    } catch (err) {
      setError(mapWorkflowError(err))
    } finally {
      setBusyAction(null)
    }
  }

  const snapshot = activeRun?.state_snapshot ?? {}
  const triage = (snapshot.triage_result ?? null) as Record<string, unknown> | null
  const retrieval = (snapshot.retrieval_result ?? null) as Record<string, unknown> | null
  const recSnapshot = (snapshot.recommendation_result ?? null) as Record<string, unknown> | null
  const commSnapshot = (snapshot.communication_draft_result ?? null) as Record<string, unknown> | null

  const canStart =
    !activeRun ||
    activeRun.workflow_status === 'COMPLETED' ||
    activeRun.workflow_status === 'COMPLETED_WITH_WARNINGS' ||
    activeRun.workflow_status === 'FAILED' ||
    activeRun.workflow_status === 'CANCELLED'

  const isWaiting = activeRun?.workflow_status === 'WAITING_FOR_REVIEW'
  const isActive =
    activeRun?.workflow_status === 'RUNNING' || activeRun?.workflow_status === 'WAITING_FOR_REVIEW'

  return (
    <div className="ops-modal-backdrop" role="dialog" aria-modal="true" aria-label="LangGraph Orchestration">
      <div className="ops-modal rec-modal">
        <div className="ops-modal-header">
          <div>
            <p className="ops-eyebrow">
              LangGraph Agent Orchestration · {role}
            </p>
            <h3>{caseSummary.title}</h3>
            <p className="ops-muted">
              Grievance {caseSummary.grievance_id}
              {caseSummary.department_id ? ` · Dept: ${caseSummary.department_id}` : ''}
            </p>
          </div>
          <button type="button" className="btn secondary small" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="rec-advisory-banner" role="note" style={{ display: 'block', lineHeight: 1.5, marginBottom: '0.9rem' }}>
          <strong>Human-in-the-Loop Boundary:</strong>{' '}
          <span>
            AI coordinates triage, RAG evidence, and drafts. Workflow completion does{' '}
            <em style={{ display: 'inline', fontStyle: 'italic' }}>not</em> resolve, reject, or
            close the grievance, and never approves or sends citizen messages automatically.
          </span>
        </div>

        <div
          className="ops-actions-row"
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: '0.6rem',
            marginBottom: '0.9rem',
          }}
        >
          <label htmlFor="wf-language-select" className="ops-muted" style={{ margin: 0 }}>
            Draft Language:
          </label>
          <select
            id="wf-language-select"
            value={language}
            onChange={(e) => setLanguage(e.target.value as CommunicationLanguage)}
            disabled={busyAction !== null}
            style={{ padding: '0.35rem 0.6rem', borderRadius: '6px', border: '1px solid #E4DFD6' }}
          >
            <option value="en">English (en)</option>
            <option value="hi">Hindi (hi)</option>
            <option value="mr">Marathi (mr)</option>
          </select>

          <button
            type="button"
            className="btn primary small"
            onClick={() => void handleStartWorkflow()}
            disabled={!canStart || busyAction !== null}
          >
            {busyAction === 'start'
              ? 'Starting…'
              : activeRun?.workflow_status === 'FAILED'
                ? 'Retry Workflow'
                : 'Start Orchestration'}
          </button>

          <button
            type="button"
            className="btn secondary small"
            onClick={() => void loadWorkflows()}
            disabled={loading || busyAction !== null}
          >
            Refresh
          </button>

          {isActive && (
            <button
              type="button"
              className="btn secondary small"
              onClick={() => void handleCancel()}
              disabled={busyAction !== null}
            >
              {busyAction === 'cancel' ? 'Cancelling…' : 'Cancel Run'}
            </button>
          )}
        </div>

        {error && (
          <div className="ops-error-banner" role="alert">
            {error}
          </div>
        )}

        {loading && !activeRun ? (
          <p className="ops-muted">Loading workflow orchestration state…</p>
        ) : !activeRun ? (
          <div className="rec-empty-state">
            <p>No workflow orchestration runs recorded for this grievance yet.</p>
            <p className="ops-muted">
              Click <strong>Start Orchestration</strong> to run triage, duplicate scan, policy RAG,
              investigation context, and grounded recommendation drafting.
            </p>
          </div>
        ) : (
          <div className="rec-content-stack">
            <div
              className="rec-summary-grid"
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
                gap: '0.75rem',
                marginBottom: '0.9rem',
              }}
            >
              <div className="ops-card" style={{ padding: '0.7rem', minWidth: 0, overflowWrap: 'anywhere' }}>
                <span className="ops-muted">Workflow Status</span>
                <div><strong>{activeRun.workflow_status}</strong></div>
              </div>
              <div className="ops-card" style={{ padding: '0.7rem', minWidth: 0, overflowWrap: 'anywhere' }}>
                <span className="ops-muted">Current Stage</span>
                <div><strong>{STAGE_LABEL[activeRun.current_stage] ?? activeRun.current_stage}</strong></div>
              </div>
              <div className="ops-card" style={{ padding: '0.7rem', minWidth: 0, overflowWrap: 'anywhere' }}>
                <span className="ops-muted">Pending Human Action</span>
                <div><strong>{activeRun.pending_human_approval ?? 'None'}</strong></div>
              </div>
              <div className="ops-card" style={{ padding: '0.7rem', minWidth: 0, overflowWrap: 'anywhere' }}>
                <span className="ops-muted">Verified Evidence</span>
                <div>
                  <strong>
                    {retrieval?.evidence_available
                      ? `${String(retrieval.citation_count ?? 0)} citation(s)`
                      : 'Insufficient / None'}
                  </strong>
                </div>
              </div>
            </div>

            {activeRun.warnings.length > 0 && (
              <div className="rec-advisory-banner" role="status">
                <strong>Warnings:</strong> {activeRun.warnings.join(', ')}
              </div>
            )}

            {activeRun.workflow_status === 'FAILED' && (
              <div className="ops-error-banner" role="alert">
                <strong>Failed at {activeRun.failed_stage}:</strong>{' '}
                {activeRun.safe_error_message ?? activeRun.error_code ?? 'Stage execution error.'}
              </div>
            )}

            <div className="ops-card" style={{ padding: '0.75rem', marginBottom: '0.75rem' }}>
              <h4 style={{ marginTop: 0 }}>{t('ai:wfStageProgression')}</h4>
              <ol style={{ margin: 0, paddingLeft: '1.25rem', display: 'grid', gap: '0.25rem' }}>
                {WORKFLOW_STAGES.map((stage) => {
                  const done = activeRun.completed_stages.includes(stage)
                  const isCurrent = activeRun.current_stage === stage
                  const isFailed = activeRun.failed_stage === stage
                  const stageEvents = (history?.events ?? []).filter((ev) => ev.stage_name === stage)
                  const latestEventStatus =
                    stageEvents.length > 0 ? stageEvents[stageEvents.length - 1].stage_status : null
                  let badge = 'PENDING'
                  if (isFailed) badge = 'FAILED'
                  else if (isCurrent && isWaiting) badge = 'WAITING FOR HUMAN REVIEW'
                  else if (latestEventStatus === 'SKIPPED') badge = 'SKIPPED'
                  else if (latestEventStatus === 'WARNING') badge = 'WARNING'
                  else if (done) badge = 'COMPLETED'
                  else if (isCurrent) badge = 'IN PROGRESS'
                  return (
                    <li key={stage}>
                      <span>{STAGE_LABEL[stage] ?? stage}</span> — <strong>{badge}</strong>
                    </li>
                  )
                })}
              </ol>
            </div>

            <div className="ops-card" style={{ padding: '0.75rem', marginBottom: '0.75rem' }}>
              <h4 style={{ marginTop: 0 }}>{t('ai:wfSuggestionsVsEvidence')}</h4>
              <ul style={{ margin: 0, paddingLeft: '1.2rem', display: 'grid', gap: '0.35rem' }}>
                <li>
                  <strong>AI-Generated Suggestion (Triage):</strong>{' '}
                  {triage?.suggested_department_id
                    ? `Dept ${String(triage.suggested_department_id)}, Priority ${String(triage.suggested_priority ?? '—')} (advisory only)`
                    : 'Not available'}
                </li>
                <li>
                  <strong>Verified Evidence (RAG):</strong>{' '}
                  {retrieval
                    ? `Mode ${String(retrieval.retrieval_mode ?? '—')}, Citations: ${String(retrieval.citation_count ?? 0)}`
                    : 'Pending'}
                </li>
                <li>
                  <strong>Human-Approved Recommendation:</strong>{' '}
                  {recSnapshot
                    ? `${String(recSnapshot.review_status ?? 'DRAFT')} (Approved: ${recSnapshot.human_approved ? 'Yes' : 'No'})`
                    : 'Not generated yet'}
                </li>
                <li>
                  <strong>Human-Approved Communication:</strong>{' '}
                  {commSnapshot
                    ? `${String(commSnapshot.status ?? 'DRAFT')} (Sent: ${commSnapshot.sent ? 'Yes' : 'No'})`
                    : 'Not drafted yet'}
                </li>
              </ul>
            </div>

            {isWaiting && (
              <div className="ops-card" style={{ padding: '0.75rem', marginBottom: '0.75rem', borderColor: '#0F5C5C' }}>
                <h4 style={{ marginTop: 0 }}>
                  Human Review Required: {activeRun.pending_human_approval}
                </h4>
                <p className="ops-muted">
                  Review and approve the artifact in its dedicated panel first, then resume the
                  workflow.
                </p>
                <div
                  className="ops-actions-row"
                  style={{ display: 'flex', flexWrap: 'wrap', gap: '0.6rem', alignItems: 'center' }}
                >
                  <button
                    type="button"
                    className="btn primary small"
                    onClick={() => void handleResume('APPROVED')}
                    disabled={busyAction !== null}
                  >
                    {busyAction === 'resume' ? 'Resuming…' : 'Resume Workflow'}
                  </button>
                  <button
                    type="button"
                    className="btn secondary small"
                    onClick={() => void handleResume('PROCEED_WITH_WARNINGS')}
                    disabled={busyAction !== null}
                  >
                    Resume with Warnings
                  </button>
                </div>
              </div>
            )}

            <div
              className="ops-actions-row"
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: '0.6rem',
                alignItems: 'center',
                marginBottom: '0.75rem',
              }}
            >
              <button
                type="button"
                className="btn secondary small"
                onClick={() => onOpenRecommendation(caseSummary)}
              >
                Open Recommendation Review
              </button>
              <button
                type="button"
                className="btn secondary small"
                onClick={() => onOpenCommunication(caseSummary)}
              >
                Open Communication Drafts
              </button>
            </div>

            {history && history.events.length > 0 && (
              <div className="ops-card" style={{ padding: '0.75rem' }}>
                <h4 style={{ marginTop: 0 }}>
                  {t('ai:wfExecutionHistory', { count: history.events.length })}
                </h4>
                <ul style={{ margin: 0, paddingLeft: '1.2rem', display: 'grid', gap: '0.25rem' }}>
                  {history.events.map((ev) => (
                    <li key={ev.event_id}>
                      <strong>{ev.stage_name}</strong> [{ev.stage_status}] — {ev.summary}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {runs.length > 1 && (
              <p className="ops-muted" style={{ marginTop: '0.5rem' }}>
                Total workflow runs for this grievance: {runs.length}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
