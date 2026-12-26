import { Activity, Bell, CircleHelp, RefreshCw, Server, Signal, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ConnectionLostBanner, ErrorState, LoadingState } from '../../components/FeedbackStates'
import { type DashboardSummary, getDashboardSummary } from '../../services/api'

const DASHBOARD_REFRESH_INTERVAL = 30_000

interface DashboardScreenProps {
  canViewDevices: boolean
  canViewAlerts: boolean
}

function formatTimestamp(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}

export function DashboardScreen({ canViewDevices, canViewAlerts }: DashboardScreenProps) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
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
      const nextSummary = await getDashboardSummary()
      if (requestId.current === currentRequest) {
        setSummary(nextSummary)
      }
    } catch (error) {
      if (requestId.current === currentRequest) {
        setLoadError(error instanceof Error ? error.message : 'Could not load the dashboard.')
      }
    } finally {
      requestInFlight.current = false
      if (requestId.current === currentRequest) {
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
    }, DASHBOARD_REFRESH_INTERVAL)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      requestId.current += 1
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
    }
  }, [refresh])

  if (loading && summary === null) {
    return <LoadingState label="Loading network dashboard" />
  }
  if (summary === null && loadError !== null) {
    return (
      <ErrorState
        message={loadError}
        onRetry={() => void refresh()}
        title="Could not load dashboard"
      />
    )
  }
  if (summary === null) {
    return null
  }

  const deviceSummary = canViewDevices ? summary.devices : null
  const alertSummary = canViewAlerts ? summary.alerts : null
  const updatedAt = new Date(summary.updatedAt)

  return (
    <section aria-label="Network dashboard" className="dashboard-screen">
      {loadError !== null && <ConnectionLostBanner lastUpdatedAt={updatedAt} message={loadError} />}
      <div className="dashboard-toolbar">
        <p role="status">
          Live summary · updated{' '}
          <time dateTime={summary.updatedAt}>{formatTimestamp(summary.updatedAt)}</time>
          <span> · refreshes every 30 seconds</span>
        </p>
        <button
          aria-label="Refresh dashboard"
          className="button-secondary dashboard-refresh"
          disabled={refreshing}
          onClick={() => void refresh()}
          type="button"
        >
          <RefreshCw aria-hidden="true" size={16} />
          <span>{refreshing ? 'Updating…' : 'Refresh'}</span>
        </button>
      </div>

      <section aria-label="Network health summary" className="dashboard-stat-grid">
        {deviceSummary && (
          <>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="neutral">
                <Server aria-hidden="true" size={19} />
              </span>
              <p>Active devices</p>
              <strong>{deviceSummary.total}</strong>
            </article>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="success">
                <Signal aria-hidden="true" size={19} />
              </span>
              <p>Online</p>
              <strong>{deviceSummary.online}</strong>
            </article>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="danger">
                <TriangleAlert aria-hidden="true" size={19} />
              </span>
              <p>Offline</p>
              <strong>{deviceSummary.offline}</strong>
            </article>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="muted">
                <CircleHelp aria-hidden="true" size={19} />
              </span>
              <p>Status unknown</p>
              <strong>{deviceSummary.unknown}</strong>
            </article>
          </>
        )}
        {alertSummary && (
          <>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="danger">
                <Bell aria-hidden="true" size={19} />
              </span>
              <p>Open alerts</p>
              <strong>{alertSummary.open}</strong>
            </article>
            <article className="dashboard-stat-card">
              <span className="dashboard-stat-icon" data-tone="warning">
                <Activity aria-hidden="true" size={19} />
              </span>
              <p>Acknowledged</p>
              <strong>{alertSummary.acknowledged}</strong>
            </article>
          </>
        )}
      </section>

      {deviceSummary === null && alertSummary === null && (
        <div className="dashboard-notice">
          No device or alert summary is available for your role.
        </div>
      )}
      {deviceSummary?.total === 0 && (
        <div className="dashboard-notice">
          No active devices are being monitored yet. Add devices to start collecting network health.
        </div>
      )}

      {alertSummary && (
        <section aria-labelledby="dashboard-recent-alerts" className="dashboard-panel">
          <div className="dashboard-panel-heading">
            <div>
              <h2 id="dashboard-recent-alerts">Recent active alerts</h2>
              <p>Open and acknowledged alerts across your accessible sites.</p>
            </div>
            <a className="dashboard-view-all" href="#alerts">
              View alerts
            </a>
          </div>
          {alertSummary.recent.length === 0 ? (
            <p className="dashboard-no-alerts">No active alerts.</p>
          ) : (
            <ul aria-label="Recent active alerts" className="dashboard-alert-list">
              {alertSummary.recent.map((alert) => (
                <li className="dashboard-alert-item" key={alert.id}>
                  <span className="alert-severity" data-severity={alert.severity}>
                    {alert.severity}
                  </span>
                  <div className="dashboard-alert-copy">
                    <strong>{alert.title}</strong>
                    <span>
                      {[alert.siteName, alert.deviceName, alert.interfaceName]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </div>
                  <span className="alert-state" data-state={alert.state}>
                    {alert.state}
                  </span>
                  <time dateTime={alert.triggeredAt}>{formatTimestamp(alert.triggeredAt)}</time>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </section>
  )
}
