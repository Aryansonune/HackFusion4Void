import { fetchWithAuthRefresh } from './authSession.ts'

export interface FollowupCaseItem {
  followup_id: string
  grievance_id: string | null
  draft_id: string | null
  kind: 'DRAFT_INCOMPLETE' | 'CLARIFICATION' | 'RESOLUTION_CONFIRMATION'
  status: 'AWAITING_REPLY' | 'FLAGGED_FOR_HUMAN' | 'HUMAN_ACKNOWLEDGED' | 'CLOSED_BY_EXPLICIT_ACTION'
  title: string
  grievance_status: string | null
  priority: string | null
  department_id: string | null
  sensitive: boolean
  awaiting_since: string
  reminder_count: number
  last_reminder_at: string | null
  flagged_for_human: boolean
  flagged_reason: string | null
  closure_blocked_no_consent: boolean
  acknowledged_at: string | null
}

export interface CitizenReminderNotification {
  notification_id: string
  grievance_id: string | null
  notification_type: string
  title: string
  message: string
  is_read: boolean
  created_at: string
}

export interface SweepResult {
  drafts_checked: number
  grievances_checked: number
  reminders_sent: number
  flagged_for_human: number
  closures_blocked_no_consent: number
  ran_at: string
}

async function _json<T>(url: string, init: RequestInit, token: string): Promise<T> {
  const resp = await fetchWithAuthRefresh(url, init, token)
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}))
    throw new Error(data.detail || `Request failed (${resp.status})`)
  }
  return (await resp.json()) as T
}

export async function fetchMyReminders(
  token: string,
): Promise<{ followups: FollowupCaseItem[]; notifications: CitizenReminderNotification[] }> {
  return _json('/api/v1/followups/my-reminders', { method: 'GET' }, token)
}

export async function fetchStaffFollowups(
  token: string,
  opts: { flaggedOnly?: boolean; closureBlockedOnly?: boolean } = {},
): Promise<{ items: FollowupCaseItem[]; total: number }> {
  const params = new URLSearchParams()
  if (opts.flaggedOnly) params.set('flagged_only', 'true')
  if (opts.closureBlockedOnly) params.set('closure_blocked_only', 'true')
  const qs = params.toString() ? `?${params.toString()}` : ''
  return _json(`/api/v1/followups/cases${qs}`, { method: 'GET' }, token)
}

export async function runFollowupSweep(
  token: string,
  opts: {
    draft_reminder_minutes?: number
    resolution_reminder_minutes?: number
    urgent_no_reply_minutes?: number
    max_reminders?: number
  } = {},
): Promise<SweepResult> {
  return _json(
    '/api/v1/followups/run-sweep',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(opts),
    },
    token,
  )
}

export async function acknowledgeFollowup(
  token: string,
  followupId: string,
): Promise<FollowupCaseItem> {
  return _json(
    `/api/v1/followups/${encodeURIComponent(followupId)}/acknowledge`,
    { method: 'POST' },
    token,
  )
}
