import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiClientError } from '../api/intakeClient.ts'
import {
  adjudicateDisputedGrievance,
  dispatchMockEscalation,
  fetchDisputedGrievances,
  fetchOperationalGrievanceDetail,
  fetchOperationalGrievances,
  fetchSlaAlerts,
} from '../api/operationsClient.ts'
import { AutomationPanel } from './AutomationPanel.tsx'
import { CommunicationPanel } from './CommunicationPanel.tsx'
import { EvaluationObservabilityTab } from './EvaluationObservabilityTab.tsx'
import { OfficerGrievanceDetailPanel } from './officer/OfficerGrievanceDetailPanel.tsx'
import './officer/officer.css'
import {
  ResolutionRecommendationPanel,
  type CaseContextSummary,
} from './ResolutionRecommendationPanel.tsx'
import {
  Button,
  EmptyState,
  ErrorState,
  Input,
  LanguageSelector,
  Select,
  Skeleton,
  StatusIndicator,
  ToastProvider,
} from './ui/index.ts'
import { WorkflowOrchestrationPanel } from './WorkflowOrchestrationPanel.tsx'
import type {
  AdminAdjudicateAction,
  OperationalGrievanceDetail,
  OperationalGrievanceListItem,
  SlaAlertItem,
  SlaEscalationResponse,
  SlaRiskLevel,
} from '../types/operations.ts'

interface OperationsWorkspaceProps {
  token: string
  userEmail: string
  role: 'OFFICER' | 'ADMIN'
  onSignOut: () => void
  embedded?: boolean
}

const RISK_LABEL: Record<SlaRiskLevel, string> = {
  BREACHED: 'BREACHED',
  HIGH_BREACH_RISK: 'HIGH BREACH RISK',
  AT_RISK: 'AT RISK',
  NORMAL: 'NORMAL',
}

function formatDuration(remainingHours: number): string {
  if (remainingHours < 0) {
    return `Overdue by ${Math.abs(remainingHours).toFixed(1)}h`
  }
  return `${remainingHours.toFixed(1)}h remaining`
}

function mapErrorMessage(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 401) {
      return 'Your session has expired. Please sign in again.'
    }
    if (err.status === 403) {
      return `Permission denied: ${err.message}`
    }
    if (err.status === 404) {
      return `Record not found: ${err.message}`
    }
    if (err.status === 409) {
      return `Action blocked (conflict): ${err.message}`
    }
    return err.message
  }
  return 'An unexpected network error occurred.'
}

export function OperationsWorkspace({
  token,
  userEmail,
  role,
  onSignOut,
  embedded = false,
}: OperationsWorkspaceProps) {
  const { t } = useTranslation(['officer', 'common', 'admin'])
  const [activeTab, setActiveTab] = useState<'sla' | 'queue' | 'disputes' | 'eval'>('sla')

  // Operational queue state
  const [queueItems, setQueueItems] = useState<OperationalGrievanceListItem[]>([])
  const [queueLoading, setQueueLoading] = useState(true)
  const [queueError, setQueueError] = useState<string | null>(null)
  const [queueSearch, setQueueSearch] = useState('')
  const [queueStatusFilter, setQueueStatusFilter] = useState('ALL')

  // SLA alerts state
  const [alerts, setAlerts] = useState<SlaAlertItem[]>([])
  const [skippedInvalid, setSkippedInvalid] = useState(0)
  const [alertsLoading, setAlertsLoading] = useState(true)
  const [alertsError, setAlertsError] = useState<string | null>(null)

  // Explicit mock escalation confirmation state
  const [pendingEscalation, setPendingEscalation] = useState<SlaAlertItem | null>(null)
  const [escalating, setEscalating] = useState(false)
  const escalatingRef = useRef(false)
  const [escalationResult, setEscalationResult] = useState<SlaEscalationResponse | null>(null)
  const [escalationError, setEscalationError] = useState<string | null>(null)

  // Disputes queue state
  const [disputes, setDisputes] = useState<OperationalGrievanceListItem[]>([])
  const [disputesLoading, setDisputesLoading] = useState(true)
  const [disputesError, setDisputesError] = useState<string | null>(null)

  // Detail & history inspection state
  const [selectedDetail, setSelectedDetail] = useState<OperationalGrievanceDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)

  // Phase 4.10 Resolution Recommendation Review Panel target
  const [reviewCase, setReviewCase] = useState<CaseContextSummary | null>(null)
  // Phase 4.11 Citizen Communication Workspace target
  const [commCase, setCommCase] = useState<CaseContextSummary | null>(null)
  // Phase 4.12 LangGraph Orchestration panel target
  const [workflowCase, setWorkflowCase] = useState<CaseContextSummary | null>(null)
  // Phase 4.13 Controlled Workflow Automation panel target
  const [automationCase, setAutomationCase] = useState<CaseContextSummary | null>(null)

  // Admin-only adjudication confirmation state
  const [pendingAdjudication, setPendingAdjudication] = useState<{
    item: OperationalGrievanceListItem
    action: AdminAdjudicateAction
  } | null>(null)
  const [citizenSummary, setCitizenSummary] = useState('')
  const [rejectionReason, setRejectionReason] = useState('')
  const [adjudicating, setAdjudicating] = useState(false)
  const adjudicatingRef = useRef(false)
  const [adjudicateSuccess, setAdjudicateSuccess] = useState<string | null>(null)
  const [adjudicateError, setAdjudicateError] = useState<string | null>(null)

  const loadAlerts = useCallback(async () => {
    setAlertsLoading(true)
    setAlertsError(null)
    try {
      const data = await fetchSlaAlerts(token)
      setAlerts(data.items)
      setSkippedInvalid(data.skipped_invalid_records)
    } catch (err) {
      setAlertsError(mapErrorMessage(err))
    } finally {
      setAlertsLoading(false)
    }
  }, [token])

  const loadDisputes = useCallback(async () => {
    setDisputesLoading(true)
    setDisputesError(null)
    try {
      const data = await fetchDisputedGrievances(token, role)
      setDisputes(data.items)
    } catch (err) {
      setDisputesError(mapErrorMessage(err))
    } finally {
      setDisputesLoading(false)
    }
  }, [token, role])

  const loadQueue = useCallback(
    async (statusOverride?: string) => {
      setQueueLoading(true)
      setQueueError(null)
      const targetStatus = statusOverride ?? queueStatusFilter
      try {
        const data = await fetchOperationalGrievances(
          token,
          role,
          targetStatus === 'ALL' ? undefined : targetStatus,
        )
        setQueueItems(data.items)
      } catch (err) {
        setQueueError(mapErrorMessage(err))
      } finally {
        setQueueLoading(false)
      }
    },
    [token, role, queueStatusFilter],
  )

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const data = await fetchSlaAlerts(token)
        if (active) {
          setAlerts(data.items)
          setSkippedInvalid(data.skipped_invalid_records)
        }
      } catch (err) {
        if (active) setAlertsError(mapErrorMessage(err))
      } finally {
        if (active) setAlertsLoading(false)
      }
      try {
        const data = await fetchDisputedGrievances(token, role)
        if (active) setDisputes(data.items)
      } catch (err) {
        if (active) setDisputesError(mapErrorMessage(err))
      } finally {
        if (active) setDisputesLoading(false)
      }
      try {
        const data = await fetchOperationalGrievances(token, role)
        if (active) setQueueItems(data.items)
      } catch (err) {
        if (active) setQueueError(mapErrorMessage(err))
      } finally {
        if (active) setQueueLoading(false)
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, role])

  const breachedCount = useMemo(
    () => alerts.filter((item) => item.risk_level === 'BREACHED').length,
    [alerts],
  )

  const filteredQueueItems = useMemo(() => {
    const q = queueSearch.trim().toLowerCase()
    return queueItems.filter((item) => {
      if (queueStatusFilter !== 'ALL' && item.status !== queueStatusFilter) {
        return false
      }
      if (!q) return true
      return (
        item.grievance_id.toLowerCase().includes(q) ||
        item.department_id.toLowerCase().includes(q) ||
        item.policy_category.toLowerCase().includes(q) ||
        item.status.toLowerCase().includes(q) ||
        item.priority.toLowerCase().includes(q)
      )
    })
  }, [queueItems, queueSearch, queueStatusFilter])

  async function handleConfirmEscalation() {
    if (!pendingEscalation || escalatingRef.current) return
    escalatingRef.current = true
    setEscalating(true)
    setEscalationError(null)
    setEscalationResult(null)
    try {
      const result = await dispatchMockEscalation(token, pendingEscalation.grievance_id)
      setEscalationResult(result)
      setPendingEscalation(null)
      await loadAlerts()
    } catch (err) {
      setEscalationError(mapErrorMessage(err))
    } finally {
      setEscalating(false)
      escalatingRef.current = false
    }
  }

  async function handleLoadDetail(grievanceId: string) {
    setDetailLoading(true)
    setDetailError(null)
    try {
      const detail = await fetchOperationalGrievanceDetail(token, role, grievanceId)
      setSelectedDetail(detail)
    } catch (err) {
      setDetailError(mapErrorMessage(err))
      setSelectedDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }

  async function handleConfirmAdjudication() {
    if (role !== 'ADMIN' || !pendingAdjudication || adjudicatingRef.current) return
    const summaryTrim = citizenSummary.trim()
    const rejectTrim = rejectionReason.trim()
    if (summaryTrim.length < 5) {
      setAdjudicateError('Citizen summary must be at least 5 characters.')
      return
    }
    if (pendingAdjudication.action === 'REJECT' && rejectTrim.length < 5) {
      setAdjudicateError('Rejection reason must be at least 5 characters.')
      return
    }

    adjudicatingRef.current = true
    setAdjudicating(true)
    setAdjudicateError(null)
    setAdjudicateSuccess(null)
    try {
      const updated = await adjudicateDisputedGrievance(
        token,
        pendingAdjudication.item.grievance_id,
        {
          action: pendingAdjudication.action,
          citizen_summary: summaryTrim,
          rejection_reason:
            pendingAdjudication.action === 'REJECT' ? rejectTrim : null,
        },
      )
      setAdjudicateSuccess(
        `Grievance ${updated.grievance_id} updated to status ${updated.status}.`,
      )
      setPendingAdjudication(null)
      setCitizenSummary('')
      setRejectionReason('')
      await loadDisputes()
      await loadAlerts()
    } catch (err) {
      setAdjudicateError(mapErrorMessage(err))
    } finally {
      setAdjudicating(false)
      adjudicatingRef.current = false
    }
  }

  return (
    <ToastProvider>
      <div className={embedded ? 'ops-shell ops-embedded' : 'ops-shell'}>
        <header className="topbar">
          <div>
            {embedded ? (
              <h2 style={{ margin: 0, fontSize: '1.2rem' }}>{t('officer:adminTitle')}</h2>
            ) : (
              <h1>{role === 'ADMIN' ? t('officer:adminTitle') : t('officer:workspaceTitle')}</h1>
            )}
            <p className="muted small">
              {t('officer:signedInMeta', { email: userEmail, role })}
            </p>
          </div>
          <div className="topbar-actions">
            <LanguageSelector variant="select" />
            <button
              type="button"
              className="btn secondary"
              onClick={() => {
                void loadAlerts()
                void loadQueue()
                void loadDisputes()
              }}
            >
              {t('common:refresh')}
            </button>
            {!embedded && (
              <button type="button" className="btn secondary" onClick={onSignOut}>
                {t('common:signOut')}
              </button>
            )}
          </div>
        </header>

        <section className="ops-summary-strip" aria-label="Operational summary">
          <div className="ops-summary-cell">
            <span className="ops-summary-label">{t('officer:summarySlaAlerts')}</span>
            <span className="ops-summary-value">{alerts.length}</span>
          </div>
          <div className="ops-summary-cell">
            <span className="ops-summary-label">{t('officer:summaryBreached')}</span>
            <span className="ops-summary-value">{breachedCount}</span>
          </div>
          <div className="ops-summary-cell">
            <span className="ops-summary-label">{t('officer:summaryDisputed')}</span>
            <span className="ops-summary-value">{disputes.length}</span>
          </div>
          <div className="ops-summary-cell">
            <span className="ops-summary-label">{t('officer:summaryQueue')}</span>
            <span className="ops-summary-value">{queueItems.length}</span>
          </div>
        </section>

        <nav className="tab-row" aria-label="Operational views">
          <button
            type="button"
            className={`tab ${activeTab === 'sla' ? 'active' : ''}`}
            aria-pressed={activeTab === 'sla'}
            onClick={() => setActiveTab('sla')}
          >
            {t('officer:tabSlaAlerts', { count: alerts.length })}
          </button>
          <button
            type="button"
            className={`tab ${activeTab === 'queue' ? 'active' : ''}`}
            aria-pressed={activeTab === 'queue'}
            onClick={() => setActiveTab('queue')}
          >
            {t('officer:tabQueue', { count: queueItems.length })}
          </button>
          <button
            type="button"
            className={`tab ${activeTab === 'disputes' ? 'active' : ''}`}
            aria-pressed={activeTab === 'disputes'}
            onClick={() => setActiveTab('disputes')}
          >
            {t('officer:tabDisputed', { count: disputes.length })}
          </button>
          <button
            type="button"
            className={`tab ${activeTab === 'eval' ? 'active' : ''}`}
            aria-pressed={activeTab === 'eval'}
            onClick={() => setActiveTab('eval')}
          >
            {t('officer:tabEval')}
          </button>
        </nav>

        {activeTab === 'queue' && (
          <section className="card" aria-labelledby="queue-heading">
            <h2 id="queue-heading">{t('officer:queueHeading')}</h2>
            <p className="muted small" style={{ marginBottom: '0.9rem' }}>
              {t('officer:queueSubheading')}
            </p>

            <div className="ops-toolbar">
              <div className="ops-toolbar-search">
                <Input
                  label={t('officer:searchQueueLabel')}
                  placeholder={t('officer:searchQueuePlaceholder')}
                  value={queueSearch}
                  onChange={(e) => setQueueSearch(e.target.value)}
                />
              </div>
              <div className="ops-toolbar-filter">
                <Select
                  label={t('officer:statusFilterLabel')}
                  value={queueStatusFilter}
                  onChange={(e) => {
                    const next = e.target.value
                    setQueueStatusFilter(next)
                    void loadQueue(next)
                  }}
                >
                  <option value="ALL">{t('officer:allStatuses')}</option>
                  <option value="SUBMITTED">SUBMITTED</option>
                  <option value="ASSIGNED">ASSIGNED</option>
                  <option value="IN_PROGRESS">IN_PROGRESS</option>
                  <option value="DISPUTED">DISPUTED</option>
                  <option value="RESOLVED">RESOLVED</option>
                  <option value="CLOSED">CLOSED</option>
                  <option value="REJECTED">REJECTED</option>
                </Select>
              </div>
            </div>

            {queueLoading ? (
              <div className="ops-skeleton-stack" aria-busy="true">
                <Skeleton height={36} />
                <Skeleton height={36} />
                <Skeleton height={36} />
              </div>
            ) : queueError ? (
              <ErrorState
                title={t('officer:queueErrorTitle')}
                message={queueError}
                onRetry={() => void loadQueue()}
              />
            ) : filteredQueueItems.length === 0 ? (
              <EmptyState
                title={t('officer:emptyQueueTitle')}
                description={t('officer:emptyQueueDesc')}
                actionLabel={
                  queueSearch || queueStatusFilter !== 'ALL' ? t('officer:clearFilters') : undefined
                }
                onAction={() => {
                  setQueueSearch('')
                  setQueueStatusFilter('ALL')
                  void loadQueue('ALL')
                }}
              />
            ) : (
              <div className="ops-table-wrap">
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>Grievance ID</th>
                      <th>{t('officer:categoryLabel')} &amp; {t('officer:departmentLabel')}</th>
                      <th>Status</th>
                      <th>{t('officer:priorityLabel')} &amp; SLA</th>
                      <th>Created</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredQueueItems.map((item) => (
                      <tr key={item.grievance_id}>
                        <td>
                          <code>{item.grievance_id}</code>
                        </td>
                        <td>
                          <div>{item.policy_category}</div>
                          <div className="small muted">{item.department_id}</div>
                        </td>
                        <td>
                          <StatusIndicator status={item.status} />
                        </td>
                        <td>
                          <div>{item.priority}</div>
                          <div className="small muted">Due: {item.sla_due_at}</div>
                        </td>
                        <td className="small muted">{item.created_at}</td>
                        <td>
                          <div className="ops-action-row">
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => void handleLoadDetail(item.grievance_id)}
                            >
                              {t('officer:openDetails')}
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() =>
                                setReviewCase({
                                  grievance_id: item.grievance_id,
                                  title: item.policy_category,
                                  department_id: item.department_id,
                                  priority: item.priority,
                                  status: item.status,
                                })
                              }
                            >
                              {t('officer:reviewAi')}
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

      {activeTab === 'sla' && (
        <section className="card" aria-labelledby="sla-heading">
          <h2 id="sla-heading">Active SLA Monitoring Alerts</h2>
          <p className="muted small" style={{ marginBottom: '0.9rem' }}>
            Risk levels are computed authoritatively by the backend using immutable submission SLA
            snapshots. No automatic escalation or status changes occur on page load.
          </p>

          {escalationResult && (
            <div className="alert success" role="status">
              <strong>Mock Escalation Dispatched:</strong> Grievance{' '}
              <code>{escalationResult.grievance_id}</code> routed to mock webhook{' '}
              <code>{escalationResult.mock_webhook_id}</code> ({escalationResult.dispatch_outcome}).
              Grievance status remains unchanged.
            </div>
          )}
          {escalationError && (
            <div className="alert error" role="alert">
              {escalationError}
            </div>
          )}
          {skippedInvalid > 0 && (
            <div className="alert warning" role="status">
              {skippedInvalid} record(s) skipped due to invalid SLA timestamp snapshots.
            </div>
          )}

          {alertsLoading && <p className="muted">Loading SLA alerts…</p>}
          {!alertsLoading && alertsError && (
            <div className="alert error" role="alert">
              <p>{alertsError}</p>
              <button type="button" className="btn secondary" onClick={() => void loadAlerts()}>
                Retry
              </button>
            </div>
          )}
          {!alertsLoading && !alertsError && alerts.length === 0 && (
            <p className="muted">No active SLA alerts within your authorized scope.</p>
          )}

          {!alertsLoading && !alertsError && alerts.length > 0 && (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Grievance</th>
                    <th>Dept / Category</th>
                    <th>Status</th>
                    <th>SLA Risk</th>
                    <th>Elapsed / Remaining</th>
                    <th>Advisory</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {alerts.map((item) => (
                    <tr key={item.grievance_id}>
                      <td>
                        <div className="ops-ref">{item.grievance_id}</div>
                        <div className="small muted">{item.title}</div>
                      </td>
                      <td>
                        <div>{item.department_id}</div>
                        <div className="small muted">{item.category_id}</div>
                      </td>
                      <td>{item.status}</td>
                      <td>
                        <span className={`risk-badge risk-${item.risk_level.toLowerCase()}`}>
                          {RISK_LABEL[item.risk_level]}
                        </span>
                      </td>
                      <td>
                        <div>{item.elapsed_hours.toFixed(1)}h elapsed</div>
                        <div className="small muted">{formatDuration(item.remaining_hours)}</div>
                      </td>
                      <td className="small">{item.recommended_action}</td>
                      <td>
                        <div className="ops-actions">
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() => void handleLoadDetail(item.grievance_id)}
                          >
                            History
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setReviewCase({
                                grievance_id: item.grievance_id,
                                title: item.title,
                                department_id: item.department_id,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Review AI
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setCommCase({
                                grievance_id: item.grievance_id,
                                title: item.title,
                                department_id: item.department_id,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Communicate
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setWorkflowCase({
                                grievance_id: item.grievance_id,
                                title: item.title,
                                department_id: item.department_id,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Orchestrate
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setAutomationCase({
                                grievance_id: item.grievance_id,
                                title: item.title,
                                department_id: item.department_id,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Automation
                          </button>
                          {item.has_active_escalation ? (
                            <span className="badge">Escalated</span>
                          ) : (
                            <button
                              type="button"
                              className="btn primary small"
                              onClick={() => {
                                setEscalationError(null)
                                setEscalationResult(null)
                                setPendingEscalation(item)
                              }}
                            >
                              Mock Escalate
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {pendingEscalation && (
            <div className="confirm-gate" role="dialog" aria-label="Confirm mock escalation">
              <h3>Confirm Mock SLA Escalation</h3>
              <p className="small">
                This will dispatch a <strong>SIMULATED (MOCK)</strong> escalation for grievance{' '}
                <code>{pendingEscalation.grievance_id}</code> (risk:{' '}
                <strong>{RISK_LABEL[pendingEscalation.risk_level]}</strong>). No real external
                webhook is sent and the grievance status will not change.
              </p>
              <div className="voice-buttons">
                <button
                  type="button"
                  className="btn primary"
                  disabled={escalating}
                  onClick={() => void handleConfirmEscalation()}
                >
                  {escalating ? 'Dispatching…' : 'Confirm Mock Escalation'}
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={escalating}
                  onClick={() => setPendingEscalation(null)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {activeTab === 'disputes' && (
        <section className="card" aria-labelledby="disputes-heading">
          <h2 id="disputes-heading">Pending Disputed Grievances</h2>
          <p className="muted small" style={{ marginBottom: '0.9rem' }}>
            {role === 'ADMIN'
              ? 'Review disputed cases and execute explicit human adjudication (REOPEN, CLOSE, or REJECT).'
              : 'Read-only view of disputed grievances assigned to you. Final adjudication requires an Admin.'}
          </p>

          {adjudicateSuccess && (
            <div className="alert success" role="status">
              {adjudicateSuccess}
            </div>
          )}
          {adjudicateError && (
            <div className="alert error" role="alert">
              {adjudicateError}
            </div>
          )}

          {disputesLoading && <p className="muted">Loading disputed cases…</p>}
          {!disputesLoading && disputesError && (
            <div className="alert error" role="alert">
              <p>{disputesError}</p>
              <button type="button" className="btn secondary" onClick={() => void loadDisputes()}>
                Retry
              </button>
            </div>
          )}
          {!disputesLoading && !disputesError && disputes.length === 0 && (
            <p className="muted">No pending disputed grievances.</p>
          )}

          {!disputesLoading && !disputesError && disputes.length > 0 && (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Grievance</th>
                    <th>Category / Dept</th>
                    <th>Status</th>
                    <th>Priority</th>
                    <th>Reopened</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {disputes.map((item) => (
                    <tr key={item.grievance_id}>
                      <td className="ops-ref">{item.grievance_id}</td>
                      <td>
                        <div>{item.policy_category}</div>
                        <div className="small muted">{item.department_id}</div>
                      </td>
                      <td>{item.status}</td>
                      <td>{item.priority}</td>
                      <td>{item.reopened_count}</td>
                      <td>
                        <div className="ops-actions">
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() => void handleLoadDetail(item.grievance_id)}
                          >
                            History
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setReviewCase({
                                grievance_id: item.grievance_id,
                                title: `${item.policy_category} — ${item.policy_subcategory}`,
                                department_id: item.department_id,
                                department_name: item.policy_department_name,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Review AI
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setCommCase({
                                grievance_id: item.grievance_id,
                                title: `${item.policy_category} — ${item.policy_subcategory}`,
                                department_id: item.department_id,
                                department_name: item.policy_department_name,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Communicate
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setWorkflowCase({
                                grievance_id: item.grievance_id,
                                title: `${item.policy_category} — ${item.policy_subcategory}`,
                                department_id: item.department_id,
                                department_name: item.policy_department_name,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Orchestrate
                          </button>
                          <button
                            type="button"
                            className="btn secondary small"
                            onClick={() =>
                              setAutomationCase({
                                grievance_id: item.grievance_id,
                                title: `${item.policy_category} — ${item.policy_subcategory}`,
                                department_id: item.department_id,
                                department_name: item.policy_department_name,
                                status: item.status,
                                priority: item.priority,
                              })
                            }
                          >
                            Automation
                          </button>
                          {role === 'ADMIN' && (
                            <>
                              <button
                                type="button"
                                className="btn primary small"
                                onClick={() => {
                                  setAdjudicateError(null)
                                  setPendingAdjudication({ item, action: 'REOPEN' })
                                }}
                              >
                                Reopen
                              </button>
                              <button
                                type="button"
                                className="btn secondary small"
                                onClick={() => {
                                  setAdjudicateError(null)
                                  setPendingAdjudication({ item, action: 'CLOSE' })
                                }}
                              >
                                Close
                              </button>
                              <button
                                type="button"
                                className="btn danger small"
                                onClick={() => {
                                  setAdjudicateError(null)
                                  setPendingAdjudication({ item, action: 'REJECT' })
                                }}
                              >
                                Reject
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {role === 'ADMIN' && pendingAdjudication && (
            <div className="confirm-gate" role="dialog" aria-label="Confirm dispute adjudication">
              <h3>
                Confirm Adjudication: {pendingAdjudication.action} (
                <code>{pendingAdjudication.item.grievance_id}</code>)
              </h3>
              <label className="field">
                <span>Citizen Summary (required, min 5 chars)</span>
                <textarea
                  rows={2}
                  value={citizenSummary}
                  onChange={(e) => setCitizenSummary(e.target.value)}
                  placeholder="Clear human explanation visible to the citizen…"
                />
              </label>
              {pendingAdjudication.action === 'REJECT' && (
                <label className="field">
                  <span>Rejection Reason (required, min 5 chars)</span>
                  <textarea
                    rows={2}
                    value={rejectionReason}
                    onChange={(e) => setRejectionReason(e.target.value)}
                    placeholder="Evidence-based reason for upholding rejection…"
                  />
                </label>
              )}
              <div className="voice-buttons">
                <button
                  type="button"
                  className="btn primary"
                  disabled={adjudicating}
                  onClick={() => void handleConfirmAdjudication()}
                >
                  {adjudicating
                    ? 'Submitting…'
                    : `Confirm ${pendingAdjudication.action}`}
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={adjudicating}
                  onClick={() => {
                    setPendingAdjudication(null)
                    setCitizenSummary('')
                    setRejectionReason('')
                  }}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {activeTab === 'eval' && (
        <EvaluationObservabilityTab token={token} role={role} />
      )}

      {reviewCase && (
        <ResolutionRecommendationPanel
          key={`rec-${reviewCase.grievance_id}`}
          token={token}
          role={role}
          caseSummary={reviewCase}
          onClose={() => setReviewCase(null)}
        />
      )}

      {commCase && (
        <CommunicationPanel
          key={`comm-${commCase.grievance_id}`}
          token={token}
          role={role}
          caseSummary={commCase}
          onClose={() => setCommCase(null)}
        />
      )}

      {workflowCase && (
        <WorkflowOrchestrationPanel
          key={`wf-${workflowCase.grievance_id}`}
          token={token}
          role={role}
          caseSummary={workflowCase}
          onClose={() => setWorkflowCase(null)}
                          onOpenRecommendation={(summary) => {
                            setWorkflowCase(null)
                            setCommCase(null)
                            setReviewCase(summary)
                          }}
          onOpenCommunication={(summary) => {
            setWorkflowCase(null)
            setReviewCase(null)
            setCommCase(summary)
          }}
        />
      )}

      {automationCase && (
        <AutomationPanel
          key={`auto-${automationCase.grievance_id}`}
          token={token}
          role={role}
          caseSummary={automationCase}
          onClose={() => setAutomationCase(null)}
        />
      )}

      <OfficerGrievanceDetailPanel
        key={selectedDetail?.grievance_id ?? 'none'}
        token={token}
        role={role}
        detail={selectedDetail}
        loading={detailLoading}
        error={detailError}
        onClose={() => {
          setSelectedDetail(null)
          setDetailError(null)
        }}
        onUpdated={(updatedDetail) => {
          setSelectedDetail(updatedDetail)
          void loadQueue()
          void loadAlerts()
          void loadDisputes()
        }}
        onOpenRecommendation={(caseSummary) => setReviewCase(caseSummary)}
        onOpenCommunication={(caseSummary) => setCommCase(caseSummary)}
        onOpenWorkflow={(caseSummary) => setWorkflowCase(caseSummary)}
        onOpenAutomation={(caseSummary) => setAutomationCase(caseSummary)}
      />
      </div>
    </ToastProvider>
  )
}
