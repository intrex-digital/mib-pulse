import { AlertTriangle, CheckCircle2, Inbox, LoaderCircle, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export function LoadingState({ label = 'Loading' }: { label?: string }) {
  return (
    <div aria-busy="true" aria-live="polite" className="feedback-state" role="status">
      <LoaderCircle
        aria-hidden="true"
        className="feedback-state-icon motion-safe:animate-spin motion-reduce:animate-none"
        size={20}
      />
      <span>{label}</span>
    </div>
  )
}

interface EmptyStateProps {
  title: string
  description: string
  action?: {
    label: string
    onClick: () => void
  }
  icon?: LucideIcon
}

export function EmptyState({ title, description, action, icon: Icon = Inbox }: EmptyStateProps) {
  return (
    <section className="empty-state feedback-card">
      <span aria-hidden="true" className="empty-state-icon">
        <Icon size={22} strokeWidth={1.8} />
      </span>
      <h2>{title}</h2>
      <p>{description}</p>
      {action && (
        <button className="button-primary" onClick={action.onClick} type="button">
          {action.label}
        </button>
      )}
    </section>
  )
}

interface ErrorStateProps {
  title: string
  message: string
  onRetry?: () => void
}

export function ErrorState({ title, message, onRetry }: ErrorStateProps) {
  return (
    <section className="error-state feedback-card" role="alert">
      <span aria-hidden="true" className="error-state-icon">
        <AlertTriangle size={20} />
      </span>
      <div>
        <h2>{title}</h2>
        <p>{message}</p>
      </div>
      {onRetry && (
        <button className="button-secondary" onClick={onRetry} type="button">
          Try again
        </button>
      )}
    </section>
  )
}

export function SuccessState({ children }: { children: ReactNode }) {
  return (
    <div aria-live="polite" className="success-state" role="status">
      <CheckCircle2 aria-hidden="true" size={18} />
      <span>{children}</span>
    </div>
  )
}

export function ConnectionLostBanner({
  message,
  lastUpdatedAt,
}: {
  message: string
  lastUpdatedAt: Date | null
}) {
  const lastUpdated = lastUpdatedAt
    ? `Last successful update: ${new Intl.DateTimeFormat(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(lastUpdatedAt)}.`
    : 'No successful data has been received yet.'

  return (
    <div className="connection-lost-banner" role="alert">
      <AlertTriangle aria-hidden="true" size={19} />
      <div>
        <strong>Connection lost</strong>
        <p>{message}</p>
        <p>{lastUpdated}</p>
      </div>
    </div>
  )
}
