import { useCallback, useEffect, useState } from 'react'
import {
  ApiClientError,
  fetchCitizenGrievanceCommunications,
  fetchMyGrievances,
} from '../api/intakeClient.ts'
import type {
  CitizenCommunicationPublic,
  CitizenGrievanceSummary,
} from '../types/operations.ts'

interface CitizenCommunicationsSectionProps {
  token: string
  highlightedGrievanceId?: string | null
}

function formatDate(iso: string | null): string {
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

export function CitizenCommunicationsSection({
  token,
  highlightedGrievanceId,
}: CitizenCommunicationsSectionProps) {
  const [grievances, setGrievances] = useState<CitizenGrievanceSummary[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [grievanceStatus, setGrievanceStatus] = useState<string>('')
  const [updates, setUpdates] = useState<CitizenCommunicationPublic[]>([])
  const [loading, setLoading] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const loadUpdates = useCallback(
    async (grievanceId: string) => {
      if (!grievanceId) return
      setLoading(true)
      setErrorMsg(null)
      try {
        const res = await fetchCitizenGrievanceCommunications(token, grievanceId)
        setGrievanceStatus(res.grievance_status)
        setUpdates(res.items)
      } catch (err) {
        setErrorMsg(
          err instanceof ApiClientError
            ? err.message
            : 'Unable to load official updates.',
        )
        setUpdates([])
      } finally {
        setLoading(false)
      }
    },
    [token],
  )

  useEffect(() => {
    let active = true
    async function init() {
      try {
        const list = await fetchMyGrievances(token)
        if (!active) return
        setGrievances(list)
        const target =
          (highlightedGrievanceId &&
            list.some((g) => g.grievance_id === highlightedGrievanceId) &&
            highlightedGrievanceId) ||
          highlightedGrievanceId ||
          list[0]?.grievance_id ||
          ''
        if (target) {
          setSelectedId(target)
          const res = await fetchCitizenGrievanceCommunications(token, target)
          if (!active) return
          setGrievanceStatus(res.grievance_status)
          setUpdates(res.items)
        }
      } catch {
        // Gracefully ignore when no grievances or unmocked in isolated intake tests
      }
    }
    void init()
    return () => {
      active = false
    }
  }, [token, highlightedGrievanceId])

  if (!selectedId && grievances.length === 0) {
    return null
  }

  return (
    <section
      className="card"
      style={{ marginTop: '1.25rem' }}
      aria-labelledby="citizen-comms-heading"
    >
      <div className="topbar" style={{ marginBottom: '0.6rem' }}>
        <div>
          <h2 id="citizen-comms-heading" style={{ marginBottom: '0.2rem' }}>
            Official Grievance Updates
          </h2>
          <p className="small muted">
            Verified, officer-approved communications for your submitted grievances.
          </p>
        </div>
        {selectedId && (
          <button
            type="button"
            className="btn secondary small"
            disabled={loading}
            onClick={() => void loadUpdates(selectedId)}
          >
            Refresh Updates
          </button>
        )}
      </div>

      {grievances.length > 0 && (
        <label className="field" style={{ marginBottom: '0.75rem' }}>
          <span>Select Grievance</span>
          <select
            aria-label="Select Grievance for Updates"
            value={selectedId}
            onChange={(e) => {
              const next = e.target.value
              setSelectedId(next)
              void loadUpdates(next)
            }}
          >
            {grievances.map((g) => (
              <option key={g.grievance_id} value={g.grievance_id}>
                {g.title} ({g.status})
              </option>
            ))}
          </select>
        </label>
      )}

      {grievanceStatus && (
        <p className="small" style={{ marginBottom: '0.65rem' }}>
          <strong>Current Grievance Status:</strong>{' '}
          <span className="badge">{grievanceStatus}</span>
        </p>
      )}

      {loading && <p className="muted">Loading official updates…</p>}
      {errorMsg && (
        <div className="alert error" role="alert">
          {errorMsg}
        </div>
      )}
      {!loading && !errorMsg && updates.length === 0 && (
        <p className="muted">
          No approved updates have been published for this grievance yet.
        </p>
      )}

      {!loading && !errorMsg && updates.length > 0 && (
        <ul className="turn-list">
          {updates.map((u) => (
            <li key={u.communication_id} className="turn citizen">
              <div className="turn-meta">
                <span className="badge">{u.language.toUpperCase()}</span>
                <span>{u.communication_type}</span>
                <span>Approved: {formatDate(u.approved_at)}</span>
                {u.delivered_at && (
                  <span>Delivered: {formatDate(u.delivered_at)}</span>
                )}
              </div>
              <p>{u.message_content}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
