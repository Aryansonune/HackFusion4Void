import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import { ApiClientError } from '../api/intakeClient.ts'
import {
  editCommunicationDraft,
  fetchGrievanceCommunications,
  generateGrievanceCommunication,
  reviewCommunication,
  sendApprovedCommunication,
  submitCommunicationForReview,
} from '../api/operationsClient.ts'
import type {
  CommunicationDecision,
  CommunicationLanguage,
  CommunicationStatus,
  CommunicationType,
  OfficerCommunication,
} from '../types/operations.ts'
import type { CaseContextSummary } from './ResolutionRecommendationPanel.tsx'

interface CommunicationPanelProps {
  token: string
  role: 'OFFICER' | 'ADMIN'
  caseSummary: CaseContextSummary
  onClose?: () => void
}

const COMM_STATUS_LABEL: Record<CommunicationStatus, string> = {
  DRAFT: 'Draft',
  PENDING_REVIEW: 'Pending Officer Review',
  APPROVED: 'Approved (Ready to Send)',
  REJECTED: 'Rejected',
  NEEDS_REVISION: 'Needs Revision',
  QUEUED: 'Queued',
  SENT: 'Sent',
  FAILED: 'Delivery Failed',
}

const LANG_LABEL: Record<CommunicationLanguage, string> = {
  en: 'English (en)',
  hi: 'हिन्दी / Hindi (hi)',
  mr: 'मराठी / Marathi (mr)',
}

const TYPE_LABEL: Record<CommunicationType, string> = {
  STATUS_UPDATE: 'Status Update',
  CLARIFICATION_REQUEST: 'Clarification Request',
  RESOLUTION_NOTICE: 'Resolution Notice',
  ESCALATION_NOTICE: 'Escalation Notice',
}

function formatTs(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function mapCommError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 401) return 'Session expired. Please sign in again.'
    if (err.status === 403) return `Unauthorized: ${err.message}`
    if (err.status === 404) return `Not found: ${err.message}`
    if (err.status === 409) return `Invalid state transition: ${err.message}`
    return err.message
  }
  return 'Network error while communicating with citizen communication service.'
}

export function CommunicationPanel({
  token,
  role,
  caseSummary,
  onClose,
}: CommunicationPanelProps) {
  const { t } = useTranslation(['ai', 'common'])
  const [items, setItems] = useState<OfficerCommunication[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [language, setLanguage] = useState<CommunicationLanguage>('en')
  const [commType, setCommType] = useState<CommunicationType>('STATUS_UPDATE')

  const [draftText, setDraftText] = useState('')
  const [pendingDecision, setPendingDecision] =
    useState<CommunicationDecision | null>(null)
  const [reviewComment, setReviewComment] = useState('')

  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<string | null>(null)

  const syncSelection = useCallback(
    (list: OfficerCommunication[], preferId?: string) => {
      setItems(list)
      if (list.length === 0) {
        setSelectedId(null)
        setDraftText('')
        return
      }
      const chosen =
        (preferId && list.find((c) => c.communication_id === preferId)) ||
        list[0]
      setSelectedId(chosen.communication_id)
      setDraftText(chosen.draft_content)
    },
    [],
  )

  const loadCommunications = useCallback(
    async (preferId?: string) => {
      setLoading(true)
      setLoadError(null)
      try {
        const res = await fetchGrievanceCommunications(
          token,
          caseSummary.grievance_id,
        )
        syncSelection(res.items, preferId)
      } catch (err) {
        setLoadError(mapCommError(err))
        syncSelection([])
      } finally {
        setLoading(false)
      }
    },
    [token, caseSummary.grievance_id, syncSelection],
  )

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const res = await fetchGrievanceCommunications(
          token,
          caseSummary.grievance_id,
        )
        if (!active) return
        syncSelection(res.items)
      } catch (err) {
        if (!active) return
        setLoadError(mapCommError(err))
        syncSelection([])
      } finally {
        if (active) setLoading(false)
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, caseSummary.grievance_id, syncSelection])

  const activeComm =
    items.find((c) => c.communication_id === selectedId) ?? items[0] ?? null

  const canEdit =
    (activeComm?.status === 'DRAFT' || activeComm?.status === 'NEEDS_REVISION') &&
    !busy
  const canSubmit = canEdit
  const canReview = activeComm?.status === 'PENDING_REVIEW' && !busy
  const canSend =
    (activeComm?.status === 'APPROVED' || activeComm?.status === 'FAILED') && !busy

  async function handleGenerate() {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const created = await generateGrievanceCommunication(
        token,
        caseSummary.grievance_id,
        {
          communication_type: commType,
          language,
          submit_for_review: false,
        },
      )
      setActionSuccess(
        created.fallback_used
          ? `Draft generated in ${LANG_LABEL[created.language]} using deterministic verified-fact template.`
          : `Draft generated in ${LANG_LABEL[created.language]} for officer review.`,
      )
      await loadCommunications(created.communication_id)
    } catch (err) {
      setActionError(mapCommError(err))
    } finally {
      setBusy(false)
      busyRef.current = false
    }
  }

  async function handleSaveDraft() {
    if (!activeComm || busyRef.current) return
    if (draftText.trim().length < 15) {
      setActionError('Draft message must be at least 15 characters.')
      return
    }
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await editCommunicationDraft(
        token,
        activeComm.communication_id,
        { draft_content: draftText.trim() },
      )
      setActionSuccess('Draft changes saved.')
      await loadCommunications(updated.communication_id)
    } catch (err) {
      setActionError(mapCommError(err))
    } finally {
      setBusy(false)
      busyRef.current = false
    }
  }

  async function handleSubmitForReview() {
    if (!activeComm || busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await submitCommunicationForReview(
        token,
        activeComm.communication_id,
        { note: 'Submitted for review' },
      )
      setActionSuccess('Communication submitted for officer review (PENDING_REVIEW).')
      await loadCommunications(updated.communication_id)
    } catch (err) {
      setActionError(mapCommError(err))
    } finally {
      setBusy(false)
      busyRef.current = false
    }
  }

  async function handleConfirmReview() {
    if (!activeComm || !pendingDecision || busyRef.current) return
    const trimmed = reviewComment.trim()
    if (
      (pendingDecision === 'REJECTED' || pendingDecision === 'NEEDS_REVISION') &&
      !trimmed
    ) {
      setActionError(
        'A review comment is required when rejecting or requesting revision.',
      )
      return
    }
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await reviewCommunication(
        token,
        activeComm.communication_id,
        {
          decision: pendingDecision,
          review_comment: trimmed || null,
        },
      )
      setPendingDecision(null)
      setReviewComment('')
      setActionSuccess(`Communication marked ${updated.status}.`)
      await loadCommunications(updated.communication_id)
    } catch (err) {
      setActionError(mapCommError(err))
    } finally {
      setBusy(false)
      busyRef.current = false
    }
  }

  async function handleSend() {
    if (!activeComm || busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await sendApprovedCommunication(
        token,
        activeComm.communication_id,
      )
      setActionSuccess(
        updated.delivery_status === 'MOCK_DELIVERED'
          ? `Mock delivery recorded (ref: ${updated.delivery_reference_id ?? 'mock'}). No real SMS/email was sent.`
          : `Communication delivery status: ${updated.delivery_status}.`,
      )
      await loadCommunications(updated.communication_id)
    } catch (err) {
      setActionError(mapCommError(err))
    } finally {
      setBusy(false)
      busyRef.current = false
    }
  }

  return (
    <section
      className="card comm-panel"
      aria-labelledby="comm-panel-heading"
    >
      <div className="rec-case-header">
        <div className="rec-case-title-block">
          <div className="comm-eyebrow">
            Phase 4.11 Citizen Communication Intelligence · {role}
          </div>
          <h2 id="comm-panel-heading">{t('ai:commHeading')}</h2>
          <div className="rec-case-meta">
            <span>
              <strong>Grievance:</strong>{' '}
              <code className="ops-ref">{caseSummary.grievance_id}</code>
            </span>
            {caseSummary.title && (
              <span>
                <strong>Subject:</strong> {caseSummary.title}
              </span>
            )}
            {caseSummary.department_id && (
              <span>
                <strong>Dept:</strong> {caseSummary.department_id}
              </span>
            )}
            {caseSummary.status && (
              <span className="badge">Status: {caseSummary.status}</span>
            )}
          </div>
        </div>
        <div className="rec-header-actions">
          <button
            type="button"
            className="btn secondary"
            disabled={loading || busy}
            onClick={() => void loadCommunications()}
          >
            Refresh
          </button>
          {onClose && (
            <button type="button" className="btn secondary" onClick={onClose}>
              Close
            </button>
          )}
        </div>
      </div>

      {/* Generator Controls */}
      <div className="comm-generator-bar">
        <label className="field">
          <span>Target Language</span>
          <select
            aria-label="Target Language"
            value={language}
            disabled={busy}
            onChange={(e) =>
              setLanguage(e.target.value as CommunicationLanguage)
            }
          >
            <option value="en">English (en)</option>
            <option value="hi">हिन्दी — Hindi (hi)</option>
            <option value="mr">मराठी — Marathi (mr)</option>
          </select>
        </label>

        <label className="field">
          <span>Communication Type</span>
          <select
            aria-label="Communication Type"
            value={commType}
            disabled={busy}
            onChange={(e) =>
              setCommType(e.target.value as CommunicationType)
            }
          >
            <option value="STATUS_UPDATE">Status Update</option>
            <option value="CLARIFICATION_REQUEST">Clarification Request</option>
            <option value="RESOLUTION_NOTICE">Resolution Notice</option>
            <option value="ESCALATION_NOTICE">Escalation Notice</option>
          </select>
        </label>

        <button
          type="button"
          className="btn comm-teal-btn"
          disabled={busy}
          onClick={() => void handleGenerate()}
        >
          {busy ? 'Working…' : 'Generate Citizen Update'}
        </button>
      </div>

      {actionSuccess && (
        <div className="alert success" role="status">
          {actionSuccess}
        </div>
      )}
      {actionError && !pendingDecision && (
        <div className="alert error" role="alert">
          {actionError}
        </div>
      )}

      {loading && (
        <div className="rec-skeleton" aria-busy="true">
          <div className="rec-skeleton-line wide" />
          <div className="rec-skeleton-line" />
        </div>
      )}

      {!loading && loadError && (
        <div className="alert error" role="alert">
          <p>{loadError}</p>
          <button
            type="button"
            className="btn secondary"
            onClick={() => void loadCommunications()}
          >
            Retry
          </button>
        </div>
      )}

      {!loading && !loadError && items.length === 0 && (
        <div className="rec-empty-state">
          <h3>{t('ai:noCommsHeading')}</h3>
          <p className="muted">
            Select English, Hindi, or Marathi above and click{' '}
            <strong>Generate Citizen Update</strong> to draft an evidence-grounded
            citizen message.
          </p>
        </div>
      )}

      {!loading && !loadError && activeComm && (
        <div className="stack">
          {items.length > 1 && (
            <div className="rec-version-strip" role="tablist" aria-label="Communication drafts">
              {items.map((c, idx) => (
                <button
                  key={c.communication_id}
                  type="button"
                  role="tab"
                  aria-selected={c.communication_id === activeComm.communication_id}
                  className={`rec-version-pill ${
                    c.communication_id === activeComm.communication_id ? 'active' : ''
                  }`}
                  onClick={() => {
                    setSelectedId(c.communication_id)
                    setDraftText(c.draft_content)
                    setPendingDecision(null)
                    setActionError(null)
                  }}
                >
                  <span>#{items.length - idx}</span>
                  <span>{c.language.toUpperCase()}</span>
                  <span>{COMM_STATUS_LABEL[c.status]}</span>
                </button>
              ))}
            </div>
          )}

          {/* Overview */}
          <div className="rec-overview-grid">
            <div className="rec-meta-card">
              <span className="rec-meta-label">Communication ID</span>
              <code className="ops-ref">{activeComm.communication_id}</code>
              <span className="small muted">
                {TYPE_LABEL[activeComm.communication_type]} ·{' '}
                {LANG_LABEL[activeComm.language]}
              </span>
            </div>
            <div className="rec-meta-card">
              <span className="rec-meta-label">Approval Status</span>
              <strong>{COMM_STATUS_LABEL[activeComm.status]}</strong>
              <span className="small muted">
                {activeComm.fallback_used
                  ? 'Deterministic verified template'
                  : `${activeComm.ai_provider ?? 'ai'} · ${activeComm.ai_model_name ?? ''}`}
              </span>
            </div>
            <div className="rec-meta-card">
              <span className="rec-meta-label">Delivery Status</span>
              <strong>{activeComm.delivery_status}</strong>
              <span className="small muted">
                {activeComm.delivery_reference_id
                  ? `Ref: ${activeComm.delivery_reference_id}`
                  : 'Not dispatched yet'}
              </span>
            </div>
            <div className="rec-meta-card">
              <span className="rec-meta-label">Timestamps</span>
              <span className="small">Created: {formatTs(activeComm.created_at)}</span>
              <span className="small muted">
                {activeComm.delivered_at
                  ? `Delivered: ${formatTs(activeComm.delivered_at)}`
                  : `Approved: ${formatTs(activeComm.approved_at)}`}
              </span>
            </div>
          </div>

          {activeComm.review_comment && (
            <div className="rec-reviewer-banner">
              <strong>Officer Review Note:</strong> {activeComm.review_comment}
            </div>
          )}
          {activeComm.delivery_error_sanitized && (
            <div className="alert error" role="alert">
              Delivery Error: {activeComm.delivery_error_sanitized}
            </div>
          )}

          {/* Verified Facts vs Generated Draft */}
          <div className="two-col">
            <div className="comm-facts-box">
              <span className="rec-meta-label">
                Verified Case Facts (Ground Truth)
              </span>
              {activeComm.verified_facts.length === 0 ? (
                <p className="small muted">No verified facts recorded.</p>
              ) : (
                <ul>
                  {activeComm.verified_facts.map((fact, i) => (
                    <li key={`vf-${i}`}>{fact}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="comm-preview-box">
              <span className="rec-meta-label">
                Citizen-Facing Message Preview
              </span>
              <p className="comm-preview-text">
                {activeComm.final_content ?? draftText}
              </p>
              <p className="small muted">
                {activeComm.final_content
                  ? 'Frozen approved text — exact message visible to citizen.'
                  : 'Draft preview — citizen cannot see this until approved.'}
              </p>
            </div>
          </div>

          {/* Editable Draft Editor */}
          <div className="field">
            <span>
              Editable Draft ({LANG_LABEL[activeComm.language]})
              {!canEdit && ' — Locked after submission/approval'}
            </span>
            <textarea
              aria-label="Communication Draft Content"
              rows={4}
              value={draftText}
              disabled={!canEdit}
              onChange={(e) => setDraftText(e.target.value)}
            />
          </div>

          {/* Review & Delivery Controls */}
          <div className="rec-review-bar">
            <div className="ops-actions">
              {canEdit && (
                <button
                  type="button"
                  className="btn secondary"
                  disabled={!canEdit}
                  onClick={() => void handleSaveDraft()}
                >
                  Save Draft
                </button>
              )}
              {canSubmit && (
                <button
                  type="button"
                  className="btn comm-teal-btn"
                  disabled={!canSubmit}
                  onClick={() => void handleSubmitForReview()}
                >
                  Submit for Review
                </button>
              )}
              <button
                type="button"
                className="btn primary"
                disabled={!canReview}
                onClick={() => {
                  setActionError(null)
                  setPendingDecision('APPROVED')
                }}
              >
                Approve Update
              </button>
              <button
                type="button"
                className="btn secondary"
                disabled={!canReview}
                onClick={() => {
                  setActionError(null)
                  setPendingDecision('NEEDS_REVISION')
                }}
              >
                Request Revision
              </button>
              <button
                type="button"
                className="btn danger"
                disabled={!canReview}
                onClick={() => {
                  setActionError(null)
                  setPendingDecision('REJECTED')
                }}
              >
                Reject Update
              </button>
              {canSend && (
                <button
                  type="button"
                  className="btn comm-teal-btn"
                  disabled={!canSend}
                  onClick={() => void handleSend()}
                >
                  {activeComm.status === 'FAILED' ? 'Retry Send' : 'Send Update'}
                </button>
              )}
            </div>

            {pendingDecision && (
              <div
                className="confirm-gate"
                role="dialog"
                aria-label="Confirm communication review"
              >
                <h4>{t('ai:commConfirmDecision', { decision: pendingDecision })}</h4>
                <label className="field">
                  <span>
                    Review Comment{' '}
                    {pendingDecision === 'APPROVED' ? '(optional)' : '(required)'}
                  </span>
                  <textarea
                    rows={2}
                    value={reviewComment}
                    onChange={(e) => setReviewComment(e.target.value)}
                    placeholder="Enter review note…"
                  />
                </label>
                {actionError && (
                  <div className="alert error" role="alert" style={{ marginBottom: 0 }}>
                    {actionError}
                  </div>
                )}
                <div className="voice-buttons">
                  <button
                    type="button"
                    className="btn primary"
                    disabled={busy}
                    onClick={() => void handleConfirmReview()}
                  >
                    {busy ? 'Submitting…' : `Confirm ${pendingDecision}`}
                  </button>
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={busy}
                    onClick={() => {
                      setPendingDecision(null)
                      setReviewComment('')
                      setActionError(null)
                    }}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  )
}
