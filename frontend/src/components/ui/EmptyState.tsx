import type { ReactNode } from 'react'
import { Button } from './Button.tsx'
import { AlertCircleIcon, InfoIcon } from './icons.tsx'

export interface EmptyStateProps {
  title: string
  description: string
  icon?: ReactNode
  actionLabel?: string
  onAction?: () => void
}

export function EmptyState({
  title,
  description,
  icon,
  actionLabel,
  onAction,
}: EmptyStateProps) {
  return (
    <div className="hf-state-box">
      <div className="hf-state-icon" aria-hidden="true">
        {icon ?? <InfoIcon size={18} />}
      </div>
      <h3 className="hf-state-title">{title}</h3>
      <p className="hf-state-desc">{description}</p>
      {actionLabel && onAction && (
        <Button variant="secondary" size="sm" onClick={onAction} style={{ marginTop: '0.35rem' }}>
          {actionLabel}
        </Button>
      )}
    </div>
  )
}

export interface ErrorStateProps {
  title?: string
  message: string
  retryLabel?: string
  onRetry?: () => void
}

export function ErrorState({
  title = 'Unable to load data',
  message,
  retryLabel = 'Retry',
  onRetry,
}: ErrorStateProps) {
  return (
    <div className="hf-state-box hf-state-box--error" role="alert">
      <div className="hf-state-icon" aria-hidden="true">
        <AlertCircleIcon size={18} />
      </div>
      <h3 className="hf-state-title">{title}</h3>
      <p className="hf-state-desc">{message}</p>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry} style={{ marginTop: '0.35rem' }}>
          {retryLabel}
        </Button>
      )}
    </div>
  )
}
