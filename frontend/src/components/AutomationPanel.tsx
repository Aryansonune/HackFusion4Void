import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import { ApiClientError } from '../api/intakeClient.ts'
import {
  evaluateGrievanceAutomation,
  executeApprovedProposal,
  fetchActionProposals,
  fetchAutomationHistory,
  fetchAutomationTasks,
  reviewActionProposal,
} from '../api/operationsClient.ts'
import type {
  AutomationHistoryResponse,
  AutomationProposal,
  AutomationTask,
} from '../types/operations.ts'
import type { CaseContextSummary } from './ResolutionRecommendationPanel.tsx'

interface AutomationPanelProps {
  token: string
  role: 'OFFICER' | 'ADMIN'
  caseSummary: CaseContextSummary
  onClose: () => void
}

function mapAutomationError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return err.message
  }
  return 'Unexpected network error while communicating with automation service.'
}

export function AutomationPanel({
  token,
  role,
  caseSummary,
  onClose,
}: AutomationPanelProps) {
  const { t } = useTranslation(['ai', 'common'])
  const [tasks, setTasks] = useState<AutomationTask[]>([])
  const [proposals, setProposals] = useState<AutomationProposal[]>([])
  const [history, setHistory] = useState<AutomationHistoryResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [successMsg, setSuccessMsg] = useState<string | null>(null)
  const [reviewTarget, setReviewTarget] = useState<{
    proposal: AutomationProposal
    decision: 'APPROVED' | 'REJECTED'
  } | null>(null)
  const [reviewComment, setReviewComment] = useState('')

  const reloadAll = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [tList, pList, hist] = await Promise.all([
        fetchAutomationTasks(token, caseSummary.grievance_id),
        fetchActionProposals(token, caseSummary.grievance_id),
        fetchAutomationHistory(token, caseSummary.grievance_id),
      ])
      setTasks(tList)
      setProposals(pList)
      setHistory(hist)
    } catch (err) {
      setError(mapAutomationError(err))
    } finally {
      setLoading(false)
    }
  }, [token, caseSummary.grievance_id])

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const [tList, pList, hist] = await Promise.all([
          fetchAutomationTasks(token, caseSummary.grievance_id),
          fetchActionProposals(token, caseSummary.grievance_id),
          fetchAutomationHistory(token, caseSummary.grievance_id),
        ])
        if (!active) return
        setTasks(tList)
        setProposals(pList)
        setHistory(hist)
      } catch (err) {
        if (!active) return
        setError(mapAutomationError(err))
      } finally {
        if (active) setLoading(false)
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, caseSummary.grievance_id])

  async function handleEvaluateRules() {
    setBusy('evaluate')
    setError(null)
    setSuccessMsg(null)
    try {
      const res = await evaluateGrievanceAutomation(token, caseSummary.grievance_id)
      setSuccessMsg(
        `Evaluated rules: ${res.matched_rules.length} matched, ${res.tasks_created} new task(s), ${res.proposals_created} new proposal(s).`,
      )
      await reloadAll()
    } catch (err) {
      setError(mapAutomationError(err))
    } finally {
      setBusy(null)
    }
  }

  async function handleConfirmReview() {
    if (!reviewTarget) return
    if (reviewTarget.decision === 'REJECTED' && !reviewComment.trim()) {
      setError('A review comment is required when rejecting an action proposal.')
      return
    }
    setBusy(reviewTarget.proposal.proposal_id)
    setError(null)
    setSuccessMsg(null)
    try {
      const updated = await reviewActionProposal(
        token,
        reviewTarget.proposal.proposal_id,
        reviewTarget.decision,
        reviewComment.trim() || undefined,
      )
      setProposals((prev) =>
        prev.map((p) => (p.proposal_id === updated.proposal_id ? updated : p)),
      )
      setSuccessMsg(`Proposal ${updated.action_type} marked ${updated.status}.`)
      setReviewTarget(null)
      setReviewComment('')
      await reloadAll()
    } catch (err) {
      setError(mapAutomationError(err))
    } finally {
      setBusy(null)
    }
  }

  async function handleExecute(proposalId: string) {
    setBusy(proposalId)
    setError(null)
    setSuccessMsg(null)
    try {
      const updated = await executeApprovedProposal(token, proposalId)
      setSuccessMsg(updated.execution_outcome ?? `Executed ${updated.action_type}.`)
      await reloadAll()
    } catch (err) {
      setError(mapAutomationError(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div
      className="ops-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Controlled Workflow Automation"
    >
      <div className="ops-modal rec-modal">
        <div className="ops-modal-header">
          <div>
            <p className="ops-eyebrow">Controlled Workflow Automation · {role}</p>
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

        <div className="rec-advisory-banner" role="note" style={{ marginBottom: '0.85rem' }}>
          <strong>Approval-Gated Automation:</strong> Deterministic rules propose bounded tasks
          and actions. High-impact actions require explicit officer approval and never reject,
          close, or send citizen messages automatically.
        </div>

        <div
          className="ops-actions-row"
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: '0.6rem',
            alignItems: 'center',
            marginBottom: '0.85rem',
          }}
        >
          <button
            type="button"
            className="btn primary small"
            onClick={() => void handleEvaluateRules()}
            disabled={busy !== null}
          >
            {busy === 'evaluate' ? 'Evaluating…' : 'Evaluate Rules'}
          </button>
          <button
            type="button"
            className="btn secondary small"
            onClick={() => void reloadAll()}
            disabled={loading || busy !== null}
          >
            Refresh
          </button>
        </div>

        {error && (
          <div className="ops-error-banner" role="alert" style={{ marginBottom: '0.75rem' }}>
            {error}
          </div>
        )}
        {successMsg && (
          <div className="rec-advisory-banner" role="status" style={{ marginBottom: '0.75rem' }}>
            {successMsg}
          </div>
        )}

        {loading && tasks.length === 0 && proposals.length === 0 ? (
          <p className="ops-muted">Loading deterministic tasks and action proposals…</p>
        ) : (
          <div className="rec-content-stack" style={{ display: 'grid', gap: '0.85rem' }}>
            <div className="ops-card" style={{ padding: '0.75rem', minWidth: 0, overflowWrap: 'anywhere' }}>
              <h4 style={{ marginTop: 0 }}>{t('ai:autoTaskQueue', { count: tasks.length })}</h4>
              {tasks.length === 0 ? (
                <p className="ops-muted">No automation tasks created yet. Click Evaluate Rules.</p>
              ) : (
                <ul style={{ margin: 0, paddingLeft: '1.2rem', display: 'grid', gap: '0.45rem' }}>
                  {tasks.map((t) => (
                    <li key={t.task_id}>
                      <strong>{t.task_type}</strong> [{t.priority} · {t.status}] — {t.explanation}{' '}
                      <span className="ops-muted">({t.rule_id}@{t.rule_version})</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="ops-card" style={{ padding: '0.75rem', minWidth: 0, overflowWrap: 'anywhere' }}>
              <h4 style={{ marginTop: 0 }}>
                {t('ai:autoProposals', { count: proposals.length })}
              </h4>
              {proposals.length === 0 ? (
                <p className="ops-muted">No action proposals recorded yet.</p>
              ) : (
                <div style={{ display: 'grid', gap: '0.65rem' }}>
                  {proposals.map((p) => (
                    <div
                      key={p.proposal_id}
                      className="ops-card"
                      style={{ padding: '0.65rem', borderColor: '#E4DFD6' }}
                    >
                      <div>
                        <strong>{p.action_type}</strong> — <strong>{p.status}</strong>{' '}
                        <span className="ops-muted">({p.rule_id}@{p.rule_version})</span>
                      </div>
                      <p style={{ margin: '0.35rem 0' }}>{p.reason}</p>
                      {p.execution_outcome && (
                        <p className="ops-muted" style={{ margin: '0.25rem 0' }}>
                          Outcome: {p.execution_outcome}
                        </p>
                      )}
                      <div
                        className="ops-actions-row"
                        style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', marginTop: '0.4rem' }}
                      >
                        {p.status === 'PROPOSED' && (
                          <>
                            <button
                              type="button"
                              className="btn primary small"
                              onClick={() =>
                                setReviewTarget({ proposal: p, decision: 'APPROVED' })
                              }
                              disabled={busy !== null}
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              className="btn secondary small"
                              onClick={() =>
                                setReviewTarget({ proposal: p, decision: 'REJECTED' })
                              }
                              disabled={busy !== null}
                            >
                              Reject
                            </button>
                          </>
                        )}
                        {p.status === 'APPROVED' && (
                          <button
                            type="button"
                            className="btn primary small"
                            onClick={() => void handleExecute(p.proposal_id)}
                            disabled={busy !== null}
                          >
                            {busy === p.proposal_id ? 'Executing…' : 'Execute Approved Action'}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {reviewTarget && (
              <div className="ops-card" style={{ padding: '0.75rem', borderColor: '#0F5C5C' }}>
                <h4 style={{ marginTop: 0 }}>
                  Confirm {reviewTarget.decision}: {reviewTarget.proposal.action_type}
                </h4>
                <label htmlFor="auto-review-comment" className="ops-muted">
                  Review Comment {reviewTarget.decision === 'REJECTED' ? '(Required)' : '(Optional)'}
                </label>
                <textarea
                  id="auto-review-comment"
                  rows={2}
                  value={reviewComment}
                  onChange={(e) => setReviewComment(e.target.value)}
                  style={{ width: '100%', marginTop: '0.35rem', marginBottom: '0.5rem' }}
                />
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="btn primary small"
                    onClick={() => void handleConfirmReview()}
                    disabled={busy !== null}
                  >
                    Confirm {reviewTarget.decision}
                  </button>
                  <button
                    type="button"
                    className="btn secondary small"
                    onClick={() => {
                      setReviewTarget(null)
                      setReviewComment('')
                    }}
                    disabled={busy !== null}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {history && history.events.length > 0 && (
              <div className="ops-card" style={{ padding: '0.75rem', minWidth: 0, overflowWrap: 'anywhere' }}>
                <h4 style={{ marginTop: 0 }}>
                  {t('ai:autoHistory', { count: history.events.length })}
                </h4>
                <ul style={{ margin: 0, paddingLeft: '1.2rem', display: 'grid', gap: '0.25rem' }}>
                  {history.events.map((ev) => (
                    <li key={ev.event_id}>
                      <strong>{ev.event_type}</strong> — {ev.summary}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
