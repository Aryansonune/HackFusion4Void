import { AlertCircleIcon, CheckIcon, ClockIcon, InfoIcon, XCircleIcon } from './icons.tsx'

export type StatusTone = 'pending' | 'in_progress' | 'resolved' | 'rejected' | 'neutral'

interface StatusMeta {
  tone: StatusTone
  label: string
}

const STATUS_MAP: Record<string, StatusMeta> = {
  SUBMITTED: { tone: 'pending', label: 'Submitted' },
  PENDING: { tone: 'pending', label: 'Pending' },
  PENDING_REVIEW: { tone: 'pending', label: 'Pending Review' },
  NEEDS_REVISION: { tone: 'pending', label: 'Needs Revision' },
  AT_RISK: { tone: 'pending', label: 'At Risk' },
  HIGH_BREACH_RISK: { tone: 'pending', label: 'High Breach Risk' },
  ACTIVE: { tone: 'pending', label: 'Active' },
  IN_PROGRESS: { tone: 'in_progress', label: 'In Progress' },
  READY_FOR_REVIEW: { tone: 'in_progress', label: 'Ready for Review' },
  RESOLVED: { tone: 'resolved', label: 'Resolved' },
  CLOSED: { tone: 'resolved', label: 'Closed' },
  APPROVED: { tone: 'resolved', label: 'Approved' },
  CONFIRMED_SUBMITTED: { tone: 'resolved', label: 'Confirmed' },
  NORMAL: { tone: 'resolved', label: 'Normal' },
  REJECTED: { tone: 'rejected', label: 'Rejected' },
  BREACHED: { tone: 'rejected', label: 'Breached' },
  DISPUTED: { tone: 'rejected', label: 'Disputed' },
  ABANDONED: { tone: 'rejected', label: 'Abandoned' },
  CRITICAL: { tone: 'rejected', label: 'Critical' },
  DRAFT: { tone: 'neutral', label: 'Draft' },
}

export interface StatusIndicatorProps {
  status: string
  label?: string
  tone?: StatusTone
  className?: string
}

export function StatusIndicator({ status, label, tone, className = '' }: StatusIndicatorProps) {
  const normalized = status.trim().toUpperCase()
  const mapped = STATUS_MAP[normalized]
  const resolvedTone = tone ?? mapped?.tone ?? 'neutral'
  const resolvedLabel = label ?? mapped?.label ?? status

  const Icon =
    resolvedTone === 'resolved'
      ? CheckIcon
      : resolvedTone === 'rejected'
        ? XCircleIcon
        : resolvedTone === 'pending'
          ? AlertCircleIcon
          : resolvedTone === 'in_progress'
            ? ClockIcon
            : InfoIcon

  return (
    <span className={['hf-status', `hf-status--${resolvedTone}`, className].filter(Boolean).join(' ')}>
      <Icon size={13} />
      <span>{resolvedLabel}</span>
    </span>
  )
}
