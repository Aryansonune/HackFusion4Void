import { useEffect, useState } from 'react'
import {
  acknowledgeFollowup,
  fetchStaffFollowups,
  runFollowupSweep,
  type FollowupCaseItem,
  type SweepResult,
} from '../api/followupClient.ts'

interface SilentCitizenPanelProps {
  token: string
  role: 'ADMIN' | 'OFFICER'
}

export function SilentCitizenPanel({ token, role }: SilentCitizenPanelProps) {
  const [items, setItems] = useState<FollowupCaseItem[]>([])
  const [filter, setFilter] = useState<'ALL' | 'FLAGGED' | 'BLOCKED'>('ALL')
  const [reloadNonce, setReloadNonce] = useState(0)
  const [loading, setLoading] = useState(true)
  const [sweeping, setSweeping] = useState(false)
  const [sweepResult, setSweepResult] = useState<SweepResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    fetchStaffFollowups(token, {
      flaggedOnly: filter === 'FLAGGED',
      closureBlockedOnly: filter === 'BLOCKED',
    })
      .then((res) => {
        if (!active) return
        setItems(res.items)
        setError(null)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load follow-ups.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [filter, token, reloadNonce])

  function handleSelectFilter(next: 'ALL' | 'FLAGGED' | 'BLOCKED') {
    setLoading(true)
    setError(null)
    setFilter(next)
  }

  async function handleDemoSweep() {
    setSweeping(true)
    setError(null)
    try {
      const res = await runFollowupSweep(token, {
        draft_reminder_minutes: 0,
        resolution_reminder_minutes: 0,
        urgent_no_reply_minutes: 0,
        max_reminders: 2,
      })
      setSweepResult(res)
      setLoading(true)
      setReloadNonce((n) => n + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sweep failed.')
    } finally {
      setSweeping(false)
    }
  }

  async function handleAck(id: string) {
    try {
      await acknowledgeFollowup(token, id)
      setLoading(true)
      setReloadNonce((n) => n + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to acknowledge.')
    }
  }

  return (
    <section
      aria-label="Silent citizens and no-reply monitoring"
      style={{
        border: '1px solid #cbd5e1',
        borderRadius: 12,
        padding: 16,
        background: '#ffffff',
        marginTop: 16,
      }}
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 12, alignItems: 'center' }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: '#0f2942' }}>
            Silent Citizens &amp; Follow-Up Watch
          </h3>
          <p style={{ margin: '4px 0 0', fontSize: 12, color: '#475569' }}>
            Silence never counts as agreement. Urgent unanswered cases are flagged for human outreach.
          </p>
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          {(['ALL', 'FLAGGED', 'BLOCKED'] as const).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => handleSelectFilter(key)}
              style={{
                padding: '6px 10px',
                borderRadius: 8,
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
                border: filter === key ? '1px solid #0f2942' : '1px solid #cbd5e1',
                background: filter === key ? '#0f2942' : '#f8fafc',
                color: filter === key ? '#ffffff' : '#334155',
              }}
            >
              {key === 'ALL' ? 'All Silent Cases' : key === 'FLAGGED' ? 'Urgent Flagged' : 'Closure Blocked'}
            </button>
          ))}

          {role === 'ADMIN' && (
            <button
              type="button"
              onClick={handleDemoSweep}
              disabled={sweeping}
              style={{
                padding: '6px 12px',
                borderRadius: 8,
                fontSize: 12,
                fontWeight: 700,
                cursor: sweeping ? 'not-allowed' : 'pointer',
                border: 'none',
                background: '#a61c2e',
                color: '#ffffff',
              }}
            >
              {sweeping ? 'Running Sweep...' : 'Run Follow-Up Sweep (Demo)'}
            </button>
          )}
        </div>
      </div>

      {sweepResult && (
        <div
          style={{
            marginTop: 12,
            padding: 10,
            borderRadius: 8,
            background: '#ecfdf5',
            border: '1px solid #a7f3d0',
            fontSize: 12,
            color: '#065f46',
          }}
        >
          Sweep finished: checked <strong>{sweepResult.drafts_checked}</strong> draft(s) &amp;{' '}
          <strong>{sweepResult.grievances_checked}</strong> grievance(s) ·{' '}
          <strong>{sweepResult.reminders_sent}</strong> reminder(s) sent ·{' '}
          <strong>{sweepResult.flagged_for_human}</strong> flagged for human review ·{' '}
          <strong>{sweepResult.closures_blocked_no_consent}</strong> auto-close(s) blocked.
        </div>
      )}

      {error && (
        <div style={{ marginTop: 10, padding: 8, borderRadius: 8, background: '#fef2f2', color: '#991b1b', fontSize: 12 }}>
          {error}
        </div>
      )}

      <div style={{ marginTop: 12, display: 'grid', gap: 10 }}>
        {loading ? (
          <div style={{ fontSize: 12, color: '#64748b' }}>Loading follow-up queue...</div>
        ) : items.length === 0 ? (
          <div style={{ fontSize: 12, color: '#64748b' }}>
            No silent citizen follow-ups match this filter right now.
          </div>
        ) : (
          items.map((item) => (
            <div
              key={item.followup_id}
              style={{
                border: item.flagged_for_human ? '1px solid #fda4af' : '1px solid #e2e8f0',
                background: item.flagged_for_human ? '#fff1f2' : '#f8fafc',
                borderRadius: 10,
                padding: 12,
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'space-between',
                gap: 10,
                alignItems: 'center',
              }}
            >
              <div style={{ flex: 1, minWidth: 220 }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center', fontSize: 12 }}>
                  <strong style={{ color: '#0f2942' }}>{item.title}</strong>
                  <span style={{ padding: '2px 6px', borderRadius: 6, background: '#e2e8f0', fontSize: 10, fontWeight: 700 }}>
                    {item.kind.replaceAll('_', ' ')}
                  </span>
                  {item.flagged_for_human && (
                    <span style={{ padding: '2px 6px', borderRadius: 6, background: '#a61c2e', color: '#fff', fontSize: 10, fontWeight: 700 }}>
                      URGENT — NO REPLY
                    </span>
                  )}
                  {item.closure_blocked_no_consent && (
                    <span style={{ padding: '2px 6px', borderRadius: 6, background: '#fef3c7', color: '#92400e', fontSize: 10, fontWeight: 700 }}>
                      SILENCE ≠ CONSENT · AUTO-CLOSE BLOCKED
                    </span>
                  )}
                </div>
                <div style={{ fontSize: 11, color: '#475569', marginTop: 4 }}>
                  Reminders sent: <strong>{item.reminder_count}</strong> · Status: <strong>{item.status}</strong>
                  {item.grievance_status ? ` · Case: ${item.grievance_status}` : ''}
                </div>
                {item.flagged_reason && (
                  <div style={{ fontSize: 11, color: '#881337', marginTop: 4 }}>{item.flagged_reason}</div>
                )}
              </div>

              {item.status !== 'HUMAN_ACKNOWLEDGED' && item.flagged_for_human && (
                <button
                  type="button"
                  onClick={() => handleAck(item.followup_id)}
                  style={{
                    padding: '6px 10px',
                    borderRadius: 8,
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: 'pointer',
                    border: '1px solid #0f2942',
                    background: '#ffffff',
                    color: '#0f2942',
                  }}
                >
                  Acknowledge Outreach
                </button>
              )}
            </div>
          ))
        )}
      </div>
    </section>
  )
}
