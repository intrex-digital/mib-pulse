import { Bell, Check, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { EmptyState, ErrorState, LoadingState, SuccessState } from '../../components/FeedbackStates'
import {
  type AlertHistoryEntry,
  type AlertRecord,
  type AlertState,
  acknowledgeAlert,
  getAlertHistory,
  getAlerts,
} from '../../services/api'

interface AlertsScreenProps {
  canManageAlerts: boolean
}

type AlertFilter = AlertState | 'all'

const alertFilters: { value: AlertFilter; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'acknowledged', label: 'Acknowledged' },
  { value: 'resolved', label: 'Resolved' },
  { value: 'all', label: 'All' },
]

function stateLabel(state: AlertState): string {
  return state.charAt(0).toLocaleUpperCase() + state.slice(1)
}

function alertFilterState(filter: AlertFilter): AlertState | undefined {
  return filter === 'all' ? undefined : filter
}

export function AlertsScreen({ canManageAlerts }: AlertsScreenProps) {
  const [alerts, setAlerts] = useState<AlertRecord[]>([])
  const [filter, setFilter] = useState<AlertFilter>('open')
  const filterRef = useRef<AlertFilter>('open')
  const alertRequestId = useRef(0)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [acknowledgingId, setAcknowledgingId] = useState<number | null>(null)
  const [historySelection, setHistorySelection] = useState<{
    alertId: number | null
    requestId: number
  }>({ alertId: null, requestId: 0 })
  const [history, setHistory] = useState<AlertHistoryEntry[] | null>(null)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const selectedHistoryId = historySelection.alertId

  const loadAlerts = useCallback(async () => {
    const requestId = ++alertRequestId.current
    setLoading(true)
    setLoadError(null)
    try {
      const nextAlerts = await getAlerts(alertFilterState(filter))
      if (requestId === alertRequestId.current) {
        setAlerts(nextAlerts)
      }
    } catch (error) {
      if (requestId === alertRequestId.current) {
        setLoadError(error instanceof Error ? error.message : 'Could not load alerts.')
      }
    } finally {
      if (requestId === alertRequestId.current) {
        setLoading(false)
      }
    }
  }, [filter])

  useEffect(() => {
    void loadAlerts()
    return () => {
      alertRequestId.current += 1
    }
  }, [loadAlerts])

  useEffect(() => {
    const alertId = historySelection.alertId
    if (alertId === null) {
      return
    }
    let active = true
    setHistory(null)
    setHistoryError(null)
    setHistoryLoading(true)
    getAlertHistory(alertId)
      .then((entries) => {
        if (active) {
          setHistory(entries)
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setHistoryError(error instanceof Error ? error.message : 'Could not load history.')
        }
      })
      .finally(() => {
        if (active) {
          setHistoryLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [historySelection])

  const selectFilter = (nextFilter: AlertFilter) => {
    filterRef.current = nextFilter
    setFilter(nextFilter)
    setHistorySelection((current) => ({ ...current, alertId: null }))
    setHistory(null)
    setActionError(null)
    setSuccessMessage(null)
  }

  const toggleHistory = (alertId: number) => {
    setHistorySelection((current) => ({
      ...current,
      alertId: current.alertId === alertId ? null : alertId,
    }))
    setHistory(null)
    setHistoryError(null)
  }

  const handleAcknowledge = async (alert: AlertRecord) => {
    setAcknowledgingId(alert.id)
    setActionError(null)
    setSuccessMessage(null)
    try {
      const acknowledged = await acknowledgeAlert(alert.id)
      if (filterRef.current === 'open') {
        setAlerts((current) => current.filter((item) => item.id !== alert.id))
        setHistorySelection((current) => ({
          ...current,
          alertId: current.alertId === alert.id ? null : current.alertId,
        }))
      } else {
        setAlerts((current) =>
          current.map((item) => (item.id === acknowledged.id ? acknowledged : item)),
        )
        setHistorySelection((current) =>
          current.alertId === acknowledged.id
            ? { ...current, requestId: current.requestId + 1 }
            : current,
        )
      }
      setSuccessMessage(`Acknowledged: ${alert.title}`)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not acknowledge this alert.')
    } finally {
      setAcknowledgingId(null)
    }
  }

  if (loading) {
    const loadingLabel = filter === 'all' ? 'Loading alerts' : `Loading ${filter} alerts`
    return <LoadingState label={loadingLabel} />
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

  const emptyTitle = filter === 'all' ? 'No alerts' : `No ${filter} alerts`
  const emptyDescription =
    filter === 'open'
      ? 'New open alerts will appear here.'
      : `There are no ${filter === 'all' ? '' : `${filter} `}alerts to show.`

  return (
    <div className="alert-screen">
      <div className="alert-toolbar">
        <fieldset aria-label="Filter alerts" className="alert-filters">
          <legend className="sr-only">Filter alerts</legend>
          {alertFilters.map((option) => (
            <button
              aria-pressed={filter === option.value}
              className="alert-filter"
              key={option.value}
              onClick={() => selectFilter(option.value)}
              type="button"
            >
              {option.label}
            </button>
          ))}
        </fieldset>
        <button
          aria-label="Refresh alerts"
          className="button-secondary alert-refresh"
          disabled={loading}
          onClick={() => void loadAlerts()}
          type="button"
        >
          <RefreshCw aria-hidden="true" size={16} />
        </button>
      </div>

      {successMessage && <SuccessState>{successMessage}</SuccessState>}
      {actionError && <ErrorState message={actionError} title="Could not acknowledge alert" />}
      {alerts.length === 0 ? (
        <EmptyState description={emptyDescription} icon={Bell} title={emptyTitle} />
      ) : (
        <ul aria-label="Alerts" className="alert-card-list">
          {alerts.map((alert) => {
            const historyIsOpen = selectedHistoryId === alert.id
            const historyHeadingId = `alert-history-heading-${alert.id}`
            return (
              <li key={alert.id}>
                <article className="alert-card">
                  <div className="alert-card-heading">
                    <div className="alert-card-badges">
                      <span className="alert-severity" data-severity={alert.severity}>
                        {alert.severity}
                      </span>
                      <span className="alert-state" data-state={alert.state}>
                        {stateLabel(alert.state)}
                      </span>
                    </div>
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
                  <div className="alert-card-actions">
                    <button
                      aria-controls={historyIsOpen ? `alert-history-${alert.id}` : undefined}
                      aria-expanded={historyIsOpen}
                      className="button-secondary alert-history-toggle"
                      onClick={() => toggleHistory(alert.id)}
                      type="button"
                    >
                      {historyIsOpen ? 'Hide history' : 'View history'}
                    </button>
                    {canManageAlerts && alert.state === 'open' && (
                      <button
                        className="button-primary"
                        disabled={acknowledgingId !== null}
                        onClick={() => void handleAcknowledge(alert)}
                        type="button"
                      >
                        <Check aria-hidden="true" size={16} />
                        {acknowledgingId === alert.id ? 'Acknowledging…' : 'Acknowledge'}
                      </button>
                    )}
                  </div>
                  {historyIsOpen && (
                    <section
                      aria-labelledby={historyHeadingId}
                      className="alert-history"
                      id={`alert-history-${alert.id}`}
                    >
                      <h3 id={historyHeadingId}>Alert history</h3>
                      {historyLoading && <LoadingState label="Loading alert history" />}
                      {historyError !== null && (
                        <ErrorState
                          message={historyError}
                          onRetry={() =>
                            setHistorySelection((current) => ({
                              ...current,
                              requestId: current.requestId + 1,
                            }))
                          }
                          title="Could not load alert history"
                        />
                      )}
                      {history !== null && history.length === 0 && (
                        <p className="alert-history-empty">No history is available.</p>
                      )}
                      {history !== null && history.length > 0 && (
                        <ol
                          aria-label={`History for ${alert.title}`}
                          className="alert-history-list"
                        >
                          {history.map((entry) => (
                            <li className="alert-history-entry" key={entry.id}>
                              <div className="alert-history-heading">
                                <strong>{stateLabel(entry.toState)}</strong>
                                <time dateTime={entry.occurredAt}>
                                  {new Date(entry.occurredAt).toLocaleString()}
                                </time>
                              </div>
                              {entry.actorUsername && (
                                <p className="alert-history-actor">By {entry.actorUsername}</p>
                              )}
                              {entry.message && (
                                <p className="alert-history-message">{entry.message}</p>
                              )}
                            </li>
                          ))}
                        </ol>
                      )}
                    </section>
                  )}
                </article>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
