import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  detectGrievanceDuplicates,
  getDuplicateGroupDetail,
  getKnowledgeDiagnostics,
  ingestKnowledgeDocument,
  listDuplicateGroups,
  listGrievanceTriage,
  listKnowledgeDocuments,
  runGrievanceTriage,
  searchKnowledge,
  type Row,
} from '../../api/adminClient.ts'
import {
  fetchGrievanceRecommendations,
  fetchGrievanceWorkflows,
  fetchWorkflowHistory,
} from '../../api/operationsClient.ts'
import { EvaluationObservabilityTab } from '../EvaluationObservabilityTab.tsx'
import { grievanceLabel, ragStatus, safeText } from './adminUtils.ts'
import { LangGraphMonitor } from './LangGraphMonitor.tsx'

interface AdminAiControlSectionProps {
  token: string
  grievances: Row[]
  departments: Row[]
  auditLogs: Row[]
  categories: Row[]
  refreshSignal: string
  onSelectGrievance: (grievanceId: string) => void
}

type AiTab = 'orchestration' | 'explainability' | 'safety' | 'rag' | 'duplicates' | 'evaluations'

export function AdminAiControlSection({
  token,
  grievances,
  departments,
  auditLogs,
  categories,
  refreshSignal,
  onSelectGrievance,
}: AdminAiControlSectionProps) {
  const [tab, setTab] = useState<AiTab>('orchestration')
  const [selectedGid, setSelectedGid] = useState<string>(
    grievances[0] ? String(grievances[0].grievance_id) : '',
  )
  const [workflows, setWorkflows] = useState<Row[]>([])
  const [wfEvents, setWfEvents] = useState<Row[]>([])
  const [triageItems, setTriageItems] = useState<Row[]>([])
  const [recs, setRecs] = useState<Row[]>([])

  // RAG state
  const [kbDiag, setKbDiag] = useState<Row | null>(null)
  const [kbDocs, setKbDocs] = useState<Row[]>([])
  const [ragQuery, setRagQuery] = useState('')
  const [ragResult, setRagResult] = useState<Row | null>(null)

  // Duplicates state
  const [dupGroups, setDupGroups] = useState<Row[]>([])
  const [dupDetail, setDupDetail] = useState<Row | null>(null)
  const [dupDetectRes, setDupDetectRes] = useState<Row | null>(null)

  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const activeGid = selectedGid || (grievances[0] ? String(grievances[0].grievance_id) : '')

  const loadGrievanceAi = useCallback(async (gid: string) => {
    if (!gid) return
    setBusy(true)
    setErr('')
    try {
      const [wfRes, triRes, recRes] = await Promise.all([
        fetchGrievanceWorkflows(token, gid).catch(() => ({ items: [] })),
        listGrievanceTriage(token, gid).catch(() => ({ items: [] })),
        fetchGrievanceRecommendations(token, gid).catch(() => ({ items: [] })),
      ])
      const wfList = (Array.isArray(wfRes) ? wfRes : ((wfRes as { items?: unknown[] }).items ?? [])) as unknown as Row[]
      setWorkflows(wfList)
      setTriageItems(triRes.items ?? [])
      setRecs((recRes.items ?? []) as unknown as Row[])
      if (wfList[0]?.workflow_run_id) {
        const h = await fetchWorkflowHistory(token, String(wfList[0].workflow_run_id)).catch(() => ({
          events: [],
        }))
        setWfEvents((h.events ?? []) as unknown as Row[])
      } else {
        setWfEvents([])
      }
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Could not load AI telemetry.')
    } finally {
      setBusy(false)
    }
  }, [token])

  const loadRag = useCallback(async () => {
    setBusy(true)
    setErr('')
    try {
      const [diag, docs] = await Promise.all([
        getKnowledgeDiagnostics(token),
        listKnowledgeDocuments(token),
      ])
      setKbDiag(diag)
      setKbDocs(docs.items ?? [])
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Could not load Knowledge Base diagnostics.')
    } finally {
      setBusy(false)
    }
  }, [token])

  const loadDuplicates = useCallback(async () => {
    setBusy(true)
    setErr('')
    try {
      const res = await listDuplicateGroups(token, { limit: 50 })
      setDupGroups(res.items)
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Could not load duplicate groups.')
    } finally {
      setBusy(false)
    }
  }, [token])

  useEffect(() => {
    void Promise.resolve().then(() => {
      if ((tab === 'orchestration' || tab === 'explainability') && activeGid) {
        void loadGrievanceAi(activeGid)
      } else if (tab === 'rag') {
        void loadRag()
      } else if (tab === 'duplicates') {
        void loadDuplicates()
      }
    })
  }, [tab, activeGid, loadGrievanceAi, loadRag, loadDuplicates, refreshSignal])

  async function handleSearchRag(e: FormEvent) {
    e.preventDefault()
    if (!ragQuery.trim()) return
    setBusy(true)
    setErr('')
    try {
      const res = await searchKnowledge(token, {
        query: ragQuery.trim(),
        top_k: 5,
        include_historical_cases: true,
        historical_top_k: 3,
      })
      setRagResult(res)
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'RAG search failed.')
    } finally {
      setBusy(false)
    }
  }

  async function handleIngestDoc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    const f = new FormData(form)
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      await ingestKnowledgeDocument(token, {
        source_key: String(f.get('source_key') ?? '').trim(),
        version: Number(f.get('version') || 1),
        title: String(f.get('title') ?? '').trim(),
        department_id: String(f.get('department_id') ?? '').trim() || null,
        access_scope: String(f.get('access_scope') ?? 'OFFICER_ALL'),
        source_origin: 'SYNTHETIC_DEMO',
        is_synthetic: true,
        content_text: String(f.get('content_text') ?? '').trim(),
      })
      form.reset()
      setMsg('Knowledge document ingested successfully.')
      await loadRag()
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Document ingestion failed.')
    } finally {
      setBusy(false)
    }
  }

  const safetyCases = grievances.filter(
    (g) => Boolean(g.policy_sensitive) || Boolean(g.policy_identity_hiding) || g.policy_auto_close_allowed === false,
  )
  const safetyAudits = auditLogs.filter((a) =>
    ['AI_AUTO_CLOSE_BLOCKED', 'AI_TRIAGE_COMPLETED', 'AI_RECOMMENDATION_REVIEWED'].includes(String(a.action)),
  )

  return (
    <div>
      <div className="ad-subtabs" role="tablist" aria-label="AI Intelligence & Control tabs">
        {(
          [
            ['orchestration', 'Orchestration Monitor'],
            ['explainability', 'Decision Explainability'],
            ['safety', 'Policy Gate & Safety'],
            ['rag', 'RAG & Case Memory'],
            ['duplicates', 'Duplicate Groups'],
            ['evaluations', 'AI Evaluation & Observability'],
          ] as [AiTab, string][]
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

      {msg && <div className="ad-success">{msg}</div>}
      {err && <div className="ad-error" role="alert">{err}</div>}

      {(tab === 'orchestration' || tab === 'explainability' || tab === 'duplicates') && (
        <div className="ad-bar">
          <label className="ad-note">
            Inspect Grievance:{' '}
            <select aria-label="Select grievance for AI inspection" value={activeGid} onChange={(e) => setSelectedGid(e.target.value)}>
              {grievances.length === 0 && <option value="">No grievances available</option>}
              {grievances.map((g) => (
                <option key={String(g.grievance_id)} value={String(g.grievance_id)}>
                  {grievanceLabel(g, categories)}
                </option>
              ))}
            </select>
          </label>
          {activeGid && (
            <button type="button" onClick={() => onSelectGrievance(activeGid)}>
              Open Grievance Detail
            </button>
          )}
        </div>
      )}

      {tab === 'orchestration' && (
        <div className="ad-card">
          <h2>LangGraph AI Agent Orchestration Monitor</h2>
          <LangGraphMonitor
            key={activeGid}
            token={token}
            grievance={grievances.find((g) => String(g.grievance_id) === activeGid)}
            workflows={workflows}
            events={wfEvents}
            recommendations={recs}
            auditLogs={auditLogs}
            busy={busy}
            onStarted={() => void loadGrievanceAi(activeGid)}
          />
        </div>
      )}

      {tab === 'explainability' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>AI Decision Explainability & Evidence</h2>
            {activeGid && (
              <button
                type="button"
                className="ad-btn-primary"
                disabled={busy}
                onClick={() => {
                  setBusy(true)
                  runGrievanceTriage(token, activeGid)
                    .then(() => {
                      setMsg('Triage executed.')
                      return loadGrievanceAi(activeGid)
                    })
                    .catch((e) => setErr(e instanceof Error ? e.message : 'Triage failed.'))
                    .finally(() => setBusy(false))
                }}
              >
                Run AI Triage
              </button>
            )}
          </div>
          <div className="ad-grid-2">
            <div>
              <h3>Triage Recommendations ({triageItems.length})</h3>
              {triageItems.length === 0 ? (
                <p className="ad-note">No triage decisions recorded for this grievance.</p>
              ) : (
                triageItems.map((tItem, i) => (
                  <div key={String(tItem.triage_id ?? i)} className="ad-card">
                    <p><strong>Recommended Dept:</strong> {safeText(tItem.recommended_department_id)} · <strong>Priority:</strong> {safeText(tItem.recommended_priority)}</p>
                    <p><strong>Confidence:</strong> {safeText(tItem.confidence)} · <strong>Human Review:</strong> {tItem.requires_human_review ? 'Mandatory' : 'Standard'}</p>
                    <p className="ad-note">{safeText(tItem.rationale_summary ?? tItem.decision_reason)}</p>
                  </div>
                ))
              )}
            </div>
            <div>
              <h3>Grounded Resolution Recommendations ({recs.length})</h3>
              {recs.length === 0 ? (
                <p className="ad-note">No grounded resolution recommendations recorded for this grievance.</p>
              ) : (
                recs.map((r, i) => (
                  <div key={String(r.recommendation_id ?? i)} className="ad-card">
                    <p><strong>Status:</strong> <span className="ad-badge">{safeText(r.status)}</span> · <strong>Confidence:</strong> {safeText(r.confidence)}</p>
                    <p><strong>Action:</strong> {safeText(r.recommended_next_action)}</p>
                    <p className="ad-note">{safeText(r.explanation)}</p>
                    <p className="ad-note"><strong>Citations:</strong> {Array.isArray(r.cited_chunk_ids) && r.cited_chunk_ids.length > 0 ? r.cited_chunk_ids.join(', ') : 'None'}</p>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'safety' && (
        <div className="ad-card">
          <h2>AI Policy Gate & Safety Controls</h2>
          <p className="ad-note" style={{ marginBottom: '0.85rem' }}>
            Backend DB constraints and policy guardrails enforce mandatory human review and block autonomous
            rejection or closure. Frontend controls cannot bypass these gates.
          </p>
          <div className="ad-kpis">
            <div className="ad-kpi-box">
              <b>{safetyCases.length}</b>
              <span>Mandatory Human-Review Cases</span>
            </div>
            <div className="ad-kpi-box">
              <b>{grievances.filter((g) => Boolean(g.ai_auto_closed)).length}</b>
              <span>AI Auto-Closed (Always 0)</span>
            </div>
            <div className="ad-kpi-box">
              <b>{safetyAudits.length}</b>
              <span>Policy Gate Audit Events</span>
            </div>
          </div>
          <div className="ad-table">
            <table>
              <thead>
                <tr>
                  <th>Grievance ID</th>
                  <th>Sensitive</th>
                  <th>Identity Hiding</th>
                  <th>Auto-Close Allowed</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {safetyCases.slice(0, 25).map((g) => (
                  <tr key={String(g.grievance_id)}>
                    <td>{String(g.grievance_id)}</td>
                    <td>{g.policy_sensitive ? 'Yes' : 'No'}</td>
                    <td>{g.policy_identity_hiding ? 'Yes' : 'No'}</td>
                    <td>{g.policy_auto_close_allowed ? 'Yes' : 'Blocked'}</td>
                    <td>{safeText(g.status)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'rag' && (
        <div className="ad-card">
          <h2>RAG Knowledge Base & Historical Case Intelligence</h2>
          {kbDiag && (
            <div className="ad-kpis">
              <div className="ad-kpi-box"><b>{ragStatus(kbDiag).label}</b><span>Retrieval mode</span></div>
              <div className="ad-kpi-box"><b>{safeText(kbDiag.total_documents)}</b><span>Documents ({safeText(kbDiag.active_documents)} active)</span></div>
              <div className="ad-kpi-box"><b>{safeText(kbDiag.total_chunks)}</b><span>Chunks</span></div>
              <div className="ad-kpi-box"><b>{safeText(kbDiag.pending_pgvector_chunks)}</b><span>Pending Embeddings</span></div>
            </div>
          )}

          <form onSubmit={(e) => void handleSearchRag(e)} className="ad-form">
            <input
              aria-label="Search policy and historical memory"
              placeholder="Search SOPs and historical cases (e.g. water pipeline leak)…"
              value={ragQuery}
              onChange={(e) => setRagQuery(e.target.value)}
              style={{ flex: 1 }}
            />
            <button type="submit" disabled={busy}>Search RAG + Case Memory</button>
          </form>

          {ragResult && (
            <div className="ad-grid-2" style={{ marginBottom: '1rem' }}>
              <div className="ad-card">
                <h3>Policy Chunks ({Array.isArray(ragResult.hits) ? ragResult.hits.length : 0})</h3>
                {Array.isArray(ragResult.hits) && ragResult.hits.map((h: Row) => (
                  <div key={String(h.chunk_id)} style={{ marginBottom: '0.6rem' }}>
                    <strong>{safeText(h.title)}</strong> <span className="ad-badge">{safeText(h.retrieval_source)} · {safeText(h.score)}</span>
                    <p className="ad-note">{safeText(h.excerpt)}</p>
                  </div>
                ))}
              </div>
              <div className="ad-card">
                <h3>Historical Case Memory ({Array.isArray(ragResult.historical_cases) ? ragResult.historical_cases.length : 0})</h3>
                {Array.isArray(ragResult.historical_cases) && ragResult.historical_cases.map((hc: Row) => (
                  <div key={String(hc.grievance_id)} style={{ marginBottom: '0.6rem' }}>
                    <strong>{safeText(hc.grievance_id)}</strong> <span className="ad-badge">{safeText(hc.status)} · {safeText(hc.score)}</span>
                    <p className="ad-note">{safeText(hc.complaint_excerpt)}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <h3>Knowledge Documents ({kbDocs.length})</h3>
          <div className="ad-table" style={{ marginBottom: '1rem' }}>
            <table>
              <thead>
                <tr>
                  <th>Source Key</th>
                  <th>Title</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Scope</th>
                  <th>Chunks</th>
                </tr>
              </thead>
              <tbody>
                {kbDocs.map((d) => (
                  <tr key={String(d.document_id)}>
                    <td>{safeText(d.source_key)}</td>
                    <td>{safeText(d.title)}</td>
                    <td>v{safeText(d.version)}</td>
                    <td>{safeText(d.status)}</td>
                    <td>{safeText(d.access_scope)}</td>
                    <td>{safeText(d.chunk_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3>Ingest Synthetic Policy Document</h3>
          <form onSubmit={(e) => void handleIngestDoc(e)} className="ad-form">
            <input name="source_key" placeholder="source-key-v1" minLength={2} required />
            <input name="version" type="number" min={1} defaultValue={1} style={{ width: 85 }} />
            <input name="title" placeholder="Document Title" minLength={3} required />
            <select name="department_id" aria-label="Document department">
              <option value="">All / Global</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>
                  {String(d.department_name ?? d.name ?? d.department_id)}
                </option>
              ))}
            </select>
            <select name="access_scope" aria-label="Access scope" defaultValue="OFFICER_ALL">
              <option value="PUBLIC_CITIZEN">PUBLIC_CITIZEN</option>
              <option value="OFFICER_ALL">OFFICER_ALL</option>
              <option value="OFFICER_DEPARTMENT">OFFICER_DEPARTMENT</option>
              <option value="ADMIN_ONLY">ADMIN_ONLY</option>
            </select>
            <textarea name="content_text" placeholder="Markdown SOP text (min 20 chars)…" minLength={20} rows={2} style={{ width: '100%' }} required />
            <button type="submit" disabled={busy}>Ingest Document</button>
          </form>
        </div>
      )}

      {tab === 'duplicates' && (
        <div className="ad-card">
          <div className="ad-bar">
            <h2 style={{ marginRight: 'auto' }}>Duplicate Grievance Grouping Monitor</h2>
            {activeGid && (
              <button
                type="button"
                className="ad-btn-primary"
                disabled={busy}
                onClick={() => {
                  setBusy(true)
                  detectGrievanceDuplicates(token, activeGid)
                    .then((r) => setDupDetectRes(r))
                    .catch((e) => setErr(e instanceof Error ? e.message : 'Duplicate scan failed.'))
                    .finally(() => setBusy(false))
                }}
              >
                Scan Selected Grievance
              </button>
            )}
          </div>
          {dupDetectRes && (
            <div className="ad-success">
              Scanned grievance: {Array.isArray(dupDetectRes.candidates) ? dupDetectRes.candidates.length : 0} candidate match(es) found.
            </div>
          )}
          {dupGroups.length === 0 ? (
            <p className="ad-note">No duplicate groups recorded yet.</p>
          ) : (
            <div className="ad-table">
              <table>
                <thead>
                  <tr>
                    <th>Group ID</th>
                    <th>Department</th>
                    <th>Status</th>
                    <th>Primary Grievance</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {dupGroups.map((dg) => (
                    <tr key={String(dg.group_id)}>
                      <td>{String(dg.group_id)}</td>
                      <td>{safeText(dg.department_id)}</td>
                      <td>{safeText(dg.status)}</td>
                      <td>{safeText(dg.primary_grievance_id)}</td>
                      <td>
                        <button
                          type="button"
                          onClick={() => {
                            void getDuplicateGroupDetail(token, String(dg.group_id))
                              .then(setDupDetail)
                              .catch((e) => setErr(e instanceof Error ? e.message : 'Could not load group detail.'))
                          }}
                        >
                          Inspect Group
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {dupDetail && (
            <div className="ad-card" style={{ marginTop: '0.85rem' }}>
              <h3>Group {safeText(dupDetail.group_id)} Members</h3>
              <p className="ad-note">{JSON.stringify(dupDetail.members ?? [])}</p>
            </div>
          )}
        </div>
      )}

      {tab === 'evaluations' && (
        <div className="ad-card">
          <EvaluationObservabilityTab token={token} role="ADMIN" />
        </div>
      )}
    </div>
  )
}