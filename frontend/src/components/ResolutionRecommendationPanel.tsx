import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import '../i18n/index.ts'
import { ApiClientError } from '../api/intakeClient.ts'
import {
  fetchGrievanceRecommendations,
  generateGrievanceRecommendation,
  reviewGrievanceRecommendation,
  submitRecommendationForReview,
} from '../api/operationsClient.ts'
import type {
  RecommendationDecision,
  RecommendationStatus,
  ResolutionRecommendation,
  RetrievalMode,
} from '../types/operations.ts'

export interface CaseContextSummary {
  grievance_id: string
  title?: string
  department_id?: string
  department_name?: string
  status?: string
  priority?: string
}

interface ResolutionRecommendationPanelProps {
  token: string
  role: 'OFFICER' | 'ADMIN'
  caseSummary: CaseContextSummary
  onClose?: () => void
}

const STATUS_META: Record<
  RecommendationStatus,
  { label: string; className: string }
> = {
  DRAFT: { label: 'Draft', className: 'rec-status-draft' },
  PENDING_REVIEW: { label: 'Pending Officer Review', className: 'rec-status-pending' },
  APPROVED: { label: 'Approved (Advisory)', className: 'rec-status-approved' },
  REJECTED: { label: 'Rejected', className: 'rec-status-rejected' },
  NEEDS_REVISION: { label: 'Needs Revision', className: 'rec-status-revision' },
}

const RETRIEVAL_MODE_LABEL: Record<RetrievalMode, string> = {
  HYBRID_PGVECTOR: 'Hybrid RAG (pgvector + FTS RRF)',
  KEYWORD_ONLY_PGVECTOR_UNAVAILABLE: 'Keyword FTS Only (pgvector unavailable)',
}

function formatTimestamp(iso: string | null): string {
  if (!iso) return '—'
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return iso
  return parsed.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function mapRecError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 401) return 'Session expired. Please sign in again.'
    if (err.status === 403) return `Unauthorized: ${err.message}`
    if (err.status === 404) return `Not found: ${err.message}`
    if (err.status === 409) return `Invalid state transition: ${err.message}`
    return err.message
  }
  return 'Network error while communicating with recommendation service.'
}

export function ResolutionRecommendationPanel({
  token,
  role,
  caseSummary,
  onClose,
}: ResolutionRecommendationPanelProps) {
  const { t } = useTranslation(['ai', 'common'])
  const [items, setItems] = useState<ResolutionRecommendation[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [generating, setGenerating] = useState(false)
  const generatingRef = useRef(false)

  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)

  const [pendingDecision, setPendingDecision] =
    useState<RecommendationDecision | null>(null)
  const [reviewComment, setReviewComment] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<string | null>(null)

  const [expandedChunks, setExpandedChunks] = useState<Record<string, boolean>>({})

  const loadRecommendations = useCallback(
    async (preferId?: string) => {
      setLoading(true)
      setLoadError(null)
      try {
        const res = await fetchGrievanceRecommendations(
          token,
          caseSummary.grievance_id,
        )
        setItems(res.items)
        if (res.items.length === 0) {
          setSelectedId(null)
        } else if (preferId && res.items.some((r) => r.recommendation_id === preferId)) {
          setSelectedId(preferId)
        } else {
          setSelectedId((prev) =>
            prev && res.items.some((r) => r.recommendation_id === prev)
              ? prev
              : res.items[0].recommendation_id,
          )
        }
      } catch (err) {
        setLoadError(mapRecError(err))
        setItems([])
        setSelectedId(null)
      } finally {
        setLoading(false)
      }
    },
    [token, caseSummary.grievance_id],
  )

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const res = await fetchGrievanceRecommendations(
          token,
          caseSummary.grievance_id,
        )
        if (!active) return
        setItems(res.items)
        setSelectedId(res.items[0]?.recommendation_id ?? null)
      } catch (err) {
        if (!active) return
        setLoadError(mapRecError(err))
        setItems([])
        setSelectedId(null)
      } finally {
        if (active) setLoading(false)
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, caseSummary.grievance_id])

  const activeRec =
    items.find((r) => r.recommendation_id === selectedId) ?? items[0] ?? null

  async function handleGenerate() {
    if (generatingRef.current || submittingRef.current) return
    generatingRef.current = true
    setGenerating(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const created = await generateGrievanceRecommendation(
        token,
        caseSummary.grievance_id,
        { submit_for_review: true },
      )
      setActionSuccess(
        created.ai_provider === null && created.insufficient_evidence
          ? 'Recommendation generated in fallback review mode (AI synthesis unavailable or insufficient evidence). Parent grievance status unchanged.'
          : `Advisory recommendation ${created.recommendation_id} generated for officer review. Parent grievance status unchanged.`,
      )
      await loadRecommendations(created.recommendation_id)
    } catch (err) {
      setActionError(mapRecError(err))
    } finally {
      setGenerating(false)
      generatingRef.current = false
    }
  }

  async function handleResubmitForReview() {
    if (!activeRec || submittingRef.current || generatingRef.current) return
    submittingRef.current = true
    setSubmitting(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await submitRecommendationForReview(
        token,
        activeRec.recommendation_id,
        { note: 'Resubmitted for officer review' },
      )
      setActionSuccess(
        `Recommendation ${updated.recommendation_id} submitted for review (PENDING_REVIEW).`,
      )
      await loadRecommendations(updated.recommendation_id)
    } catch (err) {
      setActionError(mapRecError(err))
    } finally {
      setSubmitting(false)
      submittingRef.current = false
    }
  }

  async function handleConfirmReview() {
    if (!activeRec || !pendingDecision || submittingRef.current) return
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

    submittingRef.current = true
    setSubmitting(true)
    setActionError(null)
    setActionSuccess(null)
    try {
      const updated = await reviewGrievanceRecommendation(
        token,
        activeRec.recommendation_id,
        {
          decision: pendingDecision,
          review_comment: trimmed || null,
        },
      )
      setPendingDecision(null)
      setReviewComment('')
      setActionSuccess(
        `Recommendation marked ${updated.status}. Parent grievance status remains unchanged.`,
      )
      await loadRecommendations(updated.recommendation_id)
    } catch (err) {
      setActionError(mapRecError(err))
    } finally {
      setSubmitting(false)
      submittingRef.current = false
    }
  }

  function toggleChunk(chunkId: string) {
    setExpandedChunks((prev) => ({ ...prev, [chunkId]: !prev[chunkId] }))
  }

  const canReview = activeRec?.status === 'PENDING_REVIEW' && !submitting && !generating
  const canResubmit =
    (activeRec?.status === 'DRAFT' || activeRec?.status === 'NEEDS_REVISION') &&
    !submitting &&
    !generating

  const confidencePct = activeRec
    ? Math.max(0, Math.min(100, Math.round(activeRec.confidence * 100)))
    : 0

  const citedSet = new Set(activeRec?.cited_chunk_ids ?? [])
  const providerUnavailableFallback =
    Boolean(activeRec) &&
    activeRec!.ai_provider === null &&
    activeRec!.insufficient_evidence

  return (
    <section
      className="card rec-panel"
      aria-labelledby="rec-panel-heading"
    >
      {/* Refined Case Header */}
      <div className="rec-case-header">
        <div className="rec-case-title-block">
          <div className="rec-eyebrow">
            Phase 4.9/4.10 Case Investigation &amp; Grounded Advisory Review · {role}
          </div>
          <h2 id="rec-panel-heading">
            Resolution Recommendation Review
          </h2>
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
                <strong>Department:</strong>{' '}
                {caseSummary.department_name
                  ? `${caseSummary.department_name} (${caseSummary.department_id})`
                  : caseSummary.department_id}
              </span>
            )}
            {caseSummary.status && (
              <span className="badge">Case Status: {caseSummary.status}</span>
            )}
            {caseSummary.priority && (
              <span className="badge">Priority: {caseSummary.priority}</span>
            )}
          </div>
        </div>
        <div className="rec-header-actions">
          <button
            type="button"
            className="btn primary"
            disabled={generating || submitting}
            onClick={() => void handleGenerate()}
          >
            {generating ? 'Generating…' : 'Generate Recommendation'}
          </button>
          <button
            type="button"
            className="btn secondary"
            disabled={loading || generating || submitting}
            onClick={() => void loadRecommendations()}
          >
            Refresh
          </button>
          {onClose && (
            <button
              type="button"
              className="btn secondary"
              onClick={onClose}
            >
              Close
            </button>
          )}
        </div>
      </div>

      {/* Non-negotiable Advisory & Human Authority Notice */}
      <div className="rec-advisory-banner" role="note">
        <span className="badge advisory">ADVISORY ONLY</span>
        <span>
          AI recommendations are <strong>not</strong> final government decisions. Approving,
          rejecting, or requesting revision on a recommendation <strong>never</strong> closes,
          rejects, or alters the parent grievance status.
        </span>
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

      {/* Loading skeleton */}
      {(loading || generating) && (
        <div className="rec-skeleton" aria-busy="true" aria-label="Loading recommendation">
          <div className="rec-skeleton-line wide" />
          <div className="rec-skeleton-line" />
          <div className="rec-skeleton-line short" />
        </div>
      )}

      {/* Error state */}
      {!loading && loadError && (
        <div className="alert error" role="alert">
          <p>{loadError}</p>
          <button
            type="button"
            className="btn secondary"
            onClick={() => void loadRecommendations()}
          >
            Retry
          </button>
        </div>
      )}

      {/* Empty state */}
      {!loading && !loadError && items.length === 0 && (
        <div className="rec-empty-state">
          <h3>{t('ai:noRecsHeading')}</h3>
          <p className="muted">
            No advisory recommendation has been generated for this grievance. Generate one to
            retrieve department-scoped SOP evidence, identify investigation gaps, and review
            proposed next steps.
          </p>
        </div>
      )}

      {/* Active Recommendation View */}
      {!loading && !loadError && activeRec && (
        <div className="stack">
          {items.length > 1 && (
            <div className="rec-version-strip" role="tablist" aria-label="Recommendation history">
              {items.map((rec, idx) => (
                <button
                  key={rec.recommendation_id}
                  type="button"
                  role="tab"
                  aria-selected={rec.recommendation_id === activeRec.recommendation_id}
                  className={`rec-version-pill ${
                    rec.recommendation_id === activeRec.recommendation_id ? 'active' : ''
                  }`}
                  onClick={() => {
                    setSelectedId(rec.recommendation_id)
                    setPendingDecision(null)
                    setActionError(null)
                  }}
                >
                  <span>#{items.length - idx}</span>
                  <span>{STATUS_META[rec.status].label}</span>
                </button>
              ))}
            </div>
          )}

          {/* A. Recommendation Overview */}
          <div className="rec-overview-grid">
            <div className="rec-meta-card">
              <span className="rec-meta-label">Recommendation ID</span>
              <code className="ops-ref">{activeRec.recommendation_id}</code>
              <span className="small muted">
                Created {formatTimestamp(activeRec.created_at)}
              </span>
            </div>

            <div className="rec-meta-card">
              <span className="rec-meta-label">Review Status</span>
              <span className={`rec-status-badge ${STATUS_META[activeRec.status].className}`}>
                {STATUS_META[activeRec.status].label}
              </span>
              <span className="small muted">
                {activeRec.advisory_only ? 'Advisory-only enforced' : 'Standard'}
              </span>
            </div>

            <div className="rec-meta-card">
              <span className="rec-meta-label">Model Confidence</span>
              <div className="rec-confidence-row">
                <strong>{confidencePct}%</strong>
                <div
                  className="rec-confidence-bar"
                  role="progressbar"
                  aria-valuenow={confidencePct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label="Recommendation confidence"
                >
                  <div
                    className="rec-confidence-fill"
                    style={{ width: `${confidencePct}%` }}
                  />
                </div>
              </div>
              <span className="small muted">
                {activeRec.ai_model_name
                  ? `${activeRec.ai_provider ?? 'ai'} · ${activeRec.ai_model_name}`
                  : 'No live LLM synthesis used'}
              </span>
            </div>

            <div className="rec-meta-card">
              <span className="rec-meta-label">Retrieval &amp; Evidence</span>
              <span className="small">
                <strong>{RETRIEVAL_MODE_LABEL[activeRec.retrieval_mode]}</strong>
              </span>
              <span className="small muted">
                {activeRec.insufficient_evidence
                  ? 'Insufficient evidence — manual review required'
                  : `${activeRec.cited_chunk_ids.length} cited / ${activeRec.retrieved_evidence.length} retrieved`}
                {activeRec.conflicting_evidence ? ' · Conflicting versions detected' : ''}
              </span>
            </div>
          </div>

          {providerUnavailableFallback && (
            <div className="alert warning" role="status">
              <strong>AI Provider Unavailable / Fallback Active:</strong> Live AI synthesis was
              unavailable or insufficient evidence was retrieved. No recommendation text was
              fabricated; review any retrieved policy excerpts directly below.
            </div>
          )}

          {activeRec.reviewed_by_user_id && (
            <div className="rec-reviewer-banner">
              <div>
                <strong>Reviewed by:</strong>{' '}
                <code className="ops-ref">{activeRec.reviewed_by_user_id}</code> ·{' '}
                <strong>At:</strong> {formatTimestamp(activeRec.reviewed_at)}
              </div>
              {activeRec.review_comment && (
                <div className="small" style={{ marginTop: '0.25rem' }}>
                  <strong>Officer Comment:</strong> {activeRec.review_comment}
                </div>
              )}
            </div>
          )}

          {/* C. Grounded Recommendation Decision Card */}
          <div className="rec-decision-card">
            <div className="rec-section-header">
              <h3>{t('ai:groundedRecHeading')}</h3>
              {caseSummary.department_id && (
                <span className="badge">
                  Responsible Dept:{' '}
                  {caseSummary.department_name
                    ? `${caseSummary.department_name} (${caseSummary.department_id})`
                    : caseSummary.department_id}
                </span>
              )}
            </div>
            <div
              className={`rec-next-action ${
                activeRec.insufficient_evidence ? 'needs-review' : ''
              }`}
            >
              <span className="rec-meta-label">Suggested Next Action</span>
              <p>{activeRec.recommended_next_action}</p>
            </div>
            <div className="rec-subblock">
              <span className="rec-meta-label">Explanation &amp; Rationale</span>
              <p>{activeRec.explanation}</p>
            </div>
            <div className="rec-subblock">
              <span className="rec-meta-label">Uncertainty &amp; Review Guidance</span>
              <p className="muted">{activeRec.uncertainty_note}</p>
            </div>

            <div className="two-col" style={{ marginTop: '0.75rem' }}>
              <div className="rec-list-box">
                <span className="rec-meta-label">Relevant Policy / SOP References</span>
                {activeRec.sop_references.length === 0 &&
                activeRec.supporting_evidence.length === 0 ? (
                  <p className="small muted">No SOP references cited.</p>
                ) : (
                  <ul>
                    {activeRec.sop_references.map((ref, idx) => (
                      <li key={`sop-${idx}`}>{ref}</li>
                    ))}
                    {activeRec.supporting_evidence.map((ev, idx) => (
                      <li key={`sup-${idx}`}>{ev}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rec-list-box">
                <span className="rec-meta-label">Risks &amp; Limitations</span>
                {activeRec.risks_and_limitations.length === 0 ? (
                  <p className="small muted">No specific limitations recorded.</p>
                ) : (
                  <ul>
                    {activeRec.risks_and_limitations.map((risk, idx) => (
                      <li key={`risk-${idx}`}>{risk}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {activeRec.alternative_actions.length > 0 && (
              <div className="rec-subblock" style={{ marginTop: '0.75rem' }}>
                <span className="rec-meta-label">Alternative Actions</span>
                <div className="rec-alt-grid">
                  {activeRec.alternative_actions.map((alt, idx) => (
                    <div key={`alt-${idx}`} className="rec-alt-card">
                      <strong>{alt.action}</strong>
                      <p className="small">
                        <strong>When appropriate:</strong> {alt.when_appropriate}
                      </p>
                      <p className="small muted">
                        <strong>Trade-off:</strong> {alt.trade_off}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* B. Investigation Assessment (Strict separation of Facts, Claims, Assumptions, Gaps) */}
          <div className="rec-assessment-grid" aria-label="Investigation assessment">
            <div className="rec-assess-card facts">
              <h4>{t('ai:verifiedFactsHeading')}</h4>
              {activeRec.facts.length === 0 ? (
                <p className="small muted">No verified facts extracted.</p>
              ) : (
                <ul>
                  {activeRec.facts.map((fact, idx) => (
                    <li key={`fact-${idx}`}>{fact}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rec-assess-card claims">
              <h4>{t('ai:claimsHeading')}</h4>
              {activeRec.claims.length === 0 ? (
                <p className="small muted">No citizen-reported claims listed.</p>
              ) : (
                <ul>
                  {activeRec.claims.map((claim, idx) => (
                    <li key={`claim-${idx}`}>{claim}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rec-assess-card assumptions">
              <h4>{t('ai:assumptionsHeading')}</h4>
              {activeRec.assumptions.length === 0 ? (
                <p className="small muted">No unverified assumptions recorded.</p>
              ) : (
                <ul>
                  {activeRec.assumptions.map((item, idx) => (
                    <li key={`assump-${idx}`}>{item}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rec-assess-card gaps">
              <h4>{t('ai:evidenceGapsHeading')}</h4>
              {activeRec.evidence_gaps.missing_information.length === 0 &&
              activeRec.evidence_gaps.missing_documents.length === 0 &&
              activeRec.evidence_gaps.unverified_claims.length === 0 &&
              activeRec.evidence_gaps.contradictory_notes.length === 0 &&
              activeRec.evidence_gaps.officer_questions.length === 0 ? (
                <p className="small muted">No evidence gaps or contradictions flagged.</p>
              ) : (
                <div className="stack small">
                  {activeRec.evidence_gaps.missing_information.length > 0 && (
                    <div>
                      <strong>Missing Information:</strong>
                      <ul>
                        {activeRec.evidence_gaps.missing_information.map((m, i) => (
                          <li key={`mi-${i}`}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {activeRec.evidence_gaps.missing_documents.length > 0 && (
                    <div>
                      <strong>Missing Documents:</strong>
                      <ul>
                        {activeRec.evidence_gaps.missing_documents.map((m, i) => (
                          <li key={`md-${i}`}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {activeRec.evidence_gaps.unverified_claims.length > 0 && (
                    <div>
                      <strong>Unverified Claims:</strong>
                      <ul>
                        {activeRec.evidence_gaps.unverified_claims.map((m, i) => (
                          <li key={`uc-${i}`}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {activeRec.evidence_gaps.contradictory_notes.length > 0 && (
                    <div>
                      <strong>Contradictions:</strong>
                      <ul>
                        {activeRec.evidence_gaps.contradictory_notes.map((m, i) => (
                          <li key={`cn-${i}`}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {activeRec.evidence_gaps.officer_questions.length > 0 && (
                    <div>
                      <strong>Suggested Clarification Questions:</strong>
                      <ul>
                        {activeRec.evidence_gaps.officer_questions.map((q, i) => (
                          <li key={`oq-${i}`}>{q}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* D. Evidence & Citation Inspection */}
          <div className="rec-evidence-section" aria-label="Evidence and citations">
            <div className="rec-section-header">
              <h3>{t('ai:retrievedEvidenceHeading')}</h3>
              <span className="small muted">
                {activeRec.cited_chunk_ids.length} cited ·{' '}
                {activeRec.retrieved_evidence.length} retrieved
              </span>
            </div>

            {activeRec.invalid_citations_rejected > 0 && (
              <div className="alert warning" role="status">
                <strong>Citation Guardrail Triggered:</strong>{' '}
                {activeRec.invalid_citations_rejected} unretrieved or fabricated citation(s) were
                rejected by backend verification.
              </div>
            )}

            {activeRec.retrieved_evidence.length === 0 ? (
              <div className="missing-box">
                <strong>No Policy Evidence Retrieved:</strong> No authorized SOP chunks matched
                this grievance. Do not rely on ungrounded assumptions; verify policy manually.
              </div>
            ) : (
              <>
                {activeRec.cited_chunk_ids.length === 0 && (
                  <div className="alert warning" role="status">
                    No retrieved chunks were explicitly cited by the recommendation. Inspect the
                    retrieved excerpts below directly.
                  </div>
                )}
                <div className="rec-evidence-list">
                  {activeRec.retrieved_evidence.map((chunk) => {
                    const isCited = citedSet.has(chunk.chunk_id)
                    const isExpanded = Boolean(expandedChunks[chunk.chunk_id])
                    return (
                      <article
                        key={chunk.chunk_id}
                        className={`rec-chunk-card ${isCited ? 'cited' : ''}`}
                      >
                        <div className="rec-chunk-top">
                          <div>
                            <div className="rec-chunk-badges">
                              <span
                                className={`badge ${isCited ? 'rec-badge-cited' : ''}`}
                              >
                                {isCited ? 'Cited Evidence' : 'Retrieved Context'}
                              </span>
                              <span className="badge">{chunk.retrieval_source}</span>
                              {chunk.is_synthetic && (
                                <span className="badge advisory">Synthetic Demo</span>
                              )}
                              <span className="small muted">
                                Score: {chunk.score.toFixed(3)} · v{chunk.version} ({chunk.status})
                              </span>
                            </div>
                            <h4 className="rec-chunk-title">{chunk.title}</h4>
                            <div className="rec-chunk-meta small muted">
                              <span>
                                Source: <code>{chunk.source_key}</code>
                              </span>
                              <span>
                                Doc: <code className="ops-ref">{chunk.document_id}</code>
                              </span>
                              <span>
                                Chunk: <code className="ops-ref">{chunk.chunk_id}</code>
                              </span>
                            </div>
                          </div>
                          <button
                            type="button"
                            className="btn secondary small"
                            aria-expanded={isExpanded}
                            onClick={() => toggleChunk(chunk.chunk_id)}
                          >
                            {isExpanded ? 'Hide Excerpt' : 'Inspect Excerpt'}
                          </button>
                        </div>
                        {isExpanded && (
                          <pre className="rec-chunk-excerpt">{chunk.excerpt}</pre>
                        )}
                      </article>
                    )
                  })}
                </div>
              </>
            )}
          </div>

          {/* E. Controlled Human-in-the-Loop Officer Review Controls */}
          <div className="rec-review-bar" aria-label="Officer review controls">
            <div>
              <h3>{t('ai:officerDecisionHeading')}</h3>
              <p className="small muted">
                Approving approves only this advisory recommendation. Actual grievance resolution
                remains under the authorized grievance lifecycle workflow.
              </p>
            </div>
            <div className="ops-actions">
              {canResubmit && (
                <button
                  type="button"
                  className="btn secondary"
                  disabled={!canResubmit}
                  onClick={() => void handleResubmitForReview()}
                >
                  {submitting ? 'Submitting…' : 'Submit for Review'}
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
                Approve Recommendation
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
                Reject Recommendation
              </button>
            </div>

            {pendingDecision && (
              <div
                className="confirm-gate"
                role="dialog"
                aria-label="Confirm recommendation review decision"
              >
                <h4>
                  Confirm Decision: {pendingDecision} (
                  <code>{activeRec.recommendation_id}</code>)
                </h4>
                <p className="small muted">
                  {pendingDecision === 'APPROVED'
                    ? 'Approving records your review endorsement on this advisory recommendation. It will NOT close or resolve the grievance.'
                    : pendingDecision === 'REJECTED'
                      ? 'Rejecting marks this AI recommendation as rejected. It will NOT reject the citizen grievance.'
                      : 'Requesting revision returns this recommendation to NEEDS_REVISION for refinement.'}
                </p>
                <label className="field">
                  <span>
                    Review Comment{' '}
                    {pendingDecision === 'APPROVED'
                      ? '(optional)'
                      : '(required)'}
                  </span>
                  <textarea
                    rows={3}
                    value={reviewComment}
                    onChange={(e) => setReviewComment(e.target.value)}
                    placeholder={
                      pendingDecision === 'APPROVED'
                        ? 'Optional review notes for audit trail…'
                        : 'Explain why this recommendation is rejected or needs revision…'
                    }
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
                    disabled={submitting}
                    onClick={() => void handleConfirmReview()}
                  >
                    {submitting ? 'Submitting…' : `Confirm ${pendingDecision}`}
                  </button>
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={submitting}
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
