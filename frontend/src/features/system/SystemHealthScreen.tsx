import { HeartPulse, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ConnectionLostBanner,
  EmptyState,
  ErrorState,
  LoadingState,
} from '../../components/FeedbackStates'
import {
  getSystemHealth,
  type ServiceHealthStatus,
  type SystemHealthSummary,
} from '../../services/api'

const SYSTEM_HEALTH_REFRESH_INTERVAL = 15_000

function formatTimestamp(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}

function statusLabel(status: ServiceHealthStatus): string {
  if (status === 'healthy') {
    return 'Healthy'
  }
  if (status === 'disabled') {
    return 'Not configured'
  }
  return 'Unhealthy'
}

export function SystemHealthScreen() {
  const [summary, setSummary] = useState<SystemHealthSummary | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const requestInFlight = useRef(false)
  const requestId = useRef(0)

  const refresh = useCallback(async () => {
    if (requestInFlight.current) {
      return
    }
    requestInFlight.current = true
    const currentRequest = ++requestId.current
    setRefreshing(true)
    setLoadError(null)
    try {
      const nextSummary = await getSystemHealth()
      if (requestId.current === currentRequest) {
        setSummary(nextSummary)
      }
    } catch (error) {
      if (requestId.current === currentRequest) {
        setLoadError(error instanceof Error ? error.message : 'Could not check system health.')
      }
    } finally {
      if (requestId.current === currentRequest) {
        requestInFlight.current = false
        setLoading(false)
        setRefreshing(false)
      }
    }
  }, [])

  useEffect(() => {
    void refresh()
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') {
        void refresh()
      }
    }
    const interval = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        void refresh()
      }
    }, SYSTEM_HEALTH_REFRESH_INTERVAL)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      requestId.current += 1
      requestInFlight.current = false
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
    }
  }, [refresh])

  if (loading && summary === null) {
    return <LoadingState label="Checking MibPulse services" />
  }
  if (summary === null && loadError !== null) {
    return (
      <ErrorState
        message={loadError}
        onRetry={() => void refresh()}
        title="Could not load system health"
      />
    )
  }
  if (summary === null) {
    return null
  }

  return (
    <section aria-label="MibPulse service health" className="system-health-screen">
      {loadError !== null && (
        <ConnectionLostBanner lastUpdatedAt={new Date(summary.checkedAt)} message={loadError} />
      )}
      <div className="system-health-toolbar">
        <p role="status">
          Overall status{' '}
          <span className="system-health-status" data-status={summary.overallStatus}>
            {summary.overallStatus === 'healthy' ? 'Healthy' : 'Degraded'}
          </span>
          <span> · checked {formatTimestamp(summary.checkedAt)}</span>
        </p>
        <button
          aria-label="Refresh system health"
          className="button-secondary system-health-refresh"
          disabled={refreshing}
          onClick={() => void refresh()}
          type="button"
        >
          <RefreshCw aria-hidden="true" size={16} />
          <span>{refreshing ? 'Checking…' : 'Refresh'}</span>
        </button>
      </div>

      {summary.services.length === 0 ? (
        <EmptyState
          description="No service health checks were returned."
          icon={HeartPulse}
          title="No service checks"
        />
      ) : (
        <ul aria-label="MibPulse services" className="system-health-list">
          {summary.services.map((service) => (
            <li className="system-health-card" key={service.name}>
              <div>
                <h2>{service.label}</h2>
                <p>
                  {service.lastSeenAt
                    ? `Last heartbeat ${formatTimestamp(service.lastSeenAt)}`
                    : service.status === 'disabled'
                      ? 'This optional service is not enabled.'
                      : 'Responding to the latest health check.'}
                </p>
              </div>
              <span className="system-health-status" data-status={service.status}>
                {statusLabel(service.status)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
