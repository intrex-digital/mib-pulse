import { Bell, Check } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { EmptyState, ErrorState, LoadingState, SuccessState } from '../../components/FeedbackStates'
import { type AlertRecord, acknowledgeAlert, getOpenAlerts } from '../../services/api'

interface AlertsScreenProps {
  canManageAlerts: boolean
}

export function AlertsScreen({ canManageAlerts }: AlertsScreenProps) {
  const [alerts, setAlerts] = useState<AlertRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [acknowledgingId, setAcknowledgingId] = useState<number | null>(null)

  const loadAlerts = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setAlerts(await getOpenAlerts())
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Could not load alerts.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadAlerts()
  }, [loadAlerts])

  const handleAcknowledge = async (alert: AlertRecord) => {
    setAcknowledgingId(alert.id)
    setActionError(null)
    setSuccessMessage(null)
    try {
      await acknowledgeAlert(alert.id)
      setAlerts((current) => current.filter((item) => item.id !== alert.id))
      setSuccessMessage(`Acknowledged: ${alert.title}`)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not acknowledge this alert.')
    } finally {
      setAcknowledgingId(null)
    }
  }

  if (loading) {
    return <LoadingState label="Loading open alerts" />
  }
  if (loadError !== null) {
    return (
      <ErrorState
        message={loadError}
        onRetry={() => void loadAlerts()}
        title="Could not load alerts"
      />
    )
  }
  if (alerts.length === 0) {
    return (
      <div className="alert-screen">
        {successMessage && <SuccessState>{successMessage}</SuccessState>}
        <EmptyState
          description="New open alerts will appear here."
          icon={Bell}
          title="No open alerts"
        />
      </div>
    )
  }

  return (
    <div className="alert-screen">
      {successMessage && <SuccessState>{successMessage}</SuccessState>}
      {actionError && <ErrorState message={actionError} title="Could not acknowledge alert" />}
      <ul aria-label="Open alerts" className="alert-card-list">
        {alerts.map((alert) => (
          <li key={alert.id}>
            <article className="alert-card">
              <div className="alert-card-heading">
                <span className="alert-severity" data-severity={alert.severity}>
                  {alert.severity}
                </span>
                <time dateTime={alert.triggeredAt}>
                  {new Date(alert.triggeredAt).toLocaleString()}
                </time>
              </div>
              <h2>{alert.title}</h2>
              <p className="alert-location">{alert.siteName}</p>
              {(alert.deviceName || alert.interfaceName) && (
                <p className="alert-location">
                  {[alert.deviceName, alert.interfaceName].filter(Boolean).join(' · ')}
                </p>
              )}
              {alert.message && <p className="alert-message">{alert.message}</p>}
              {canManageAlerts && (
                <div className="alert-card-actions">
                  <button
                    className="button-primary"
                    disabled={acknowledgingId !== null}
                    onClick={() => void handleAcknowledge(alert)}
                    type="button"
                  >
                    <Check aria-hidden="true" size={16} />
                    {acknowledgingId === alert.id ? 'Acknowledging…' : 'Acknowledge'}
                  </button>
                </div>
              )}
            </article>
          </li>
        ))}
      </ul>
    </div>
  )
}
