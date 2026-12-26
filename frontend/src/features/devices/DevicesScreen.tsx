import { ArrowLeft, ArrowUpRight, Pencil, Plus, Power, Router, Search } from 'lucide-react'
import {
  type FormEvent,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { EmptyState, ErrorState, LoadingState, SuccessState } from '../../components/FeedbackStates'
import {
  ApiError,
  type DeviceHistory,
  type DeviceInput,
  type DeviceManagementData,
  type DeviceOverview,
  type DeviceRecord,
  deactivateDevice,
  getDeviceHistory,
  getDeviceManagementData,
  getDeviceOverview,
  type HistoryRange,
  type HistorySeries,
  type SiteOption,
  saveDevice,
} from '../../services/api'

const HISTORY_REFRESH_INTERVAL_MS = 30_000

interface DevicesScreenProps {
  canManageDevices: boolean
}

interface DeviceRoute {
  deviceId: number | null
  interfaceId: number | null
}

function getDeviceRoute(hash = window.location.hash): DeviceRoute {
  const [section, rawDeviceId, resource, rawInterfaceId] = hash.slice(1).split('/')
  const deviceId =
    section === 'devices' && rawDeviceId && /^[1-9]\d*$/.test(rawDeviceId)
      ? Number(rawDeviceId)
      : null
  const interfaceId =
    deviceId !== null &&
    resource === 'interfaces' &&
    rawInterfaceId &&
    /^[1-9]\d*$/.test(rawInterfaceId)
      ? Number(rawInterfaceId)
      : null
  return { deviceId, interfaceId }
}

function credentialSummary(device: DeviceRecord): string {
  if (device.snmpVersion === 'v2c') {
    return device.hasSnmpCommunity ? 'Community configured' : 'Community not configured'
  }
  const configured = [
    device.snmpUsername ? `User ${device.snmpUsername}` : 'No username',
    device.hasSnmpAuthKey ? 'Authentication key configured' : null,
    device.hasSnmpPrivacyKey ? 'Privacy key configured' : null,
  ].filter((value): value is string => value !== null)
  return configured.join(' · ')
}

export function DevicesScreen({ canManageDevices }: DevicesScreenProps) {
  const [data, setData] = useState<DeviceManagementData | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [editingDevice, setEditingDevice] = useState<DeviceRecord | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [deactivatingId, setDeactivatingId] = useState<number | null>(null)
  const [route, setRoute] = useState(getDeviceRoute)

  const navigateToHash = (hash: string) => {
    window.location.hash = hash
    setRoute(getDeviceRoute(hash))
  }

  const loadData = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setData(await getDeviceManagementData())
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Could not load devices.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadData()
  }, [loadData])

  useEffect(() => {
    const updateRoute = () => setRoute(getDeviceRoute())
    window.addEventListener('hashchange', updateRoute)
    return () => window.removeEventListener('hashchange', updateRoute)
  }, [])

  const filteredDevices = useMemo(() => {
    if (data === null) {
      return []
    }
    const query = search.trim().toLocaleLowerCase()
    if (!query) {
      return data.devices
    }
    return data.devices.filter((device) =>
      [
        device.name,
        device.managementAddress,
        device.site.name,
        device.snmpVersion,
        device.snmpUsername,
        device.description,
      ]
        .join(' ')
        .toLocaleLowerCase()
        .includes(query),
    )
  }, [data, search])

  const openCreateForm = () => {
    setEditingDevice(null)
    setMutationError(null)
    setSuccessMessage(null)
    setFormOpen(true)
  }

  const openEditForm = (device: DeviceRecord) => {
    setEditingDevice(device)
    setMutationError(null)
    setSuccessMessage(null)
    setFormOpen(true)
  }

  const handleSave = async (input: DeviceInput) => {
    setSaving(true)
    setMutationError(null)
    setSuccessMessage(null)
    try {
      const savedDevice = await saveDevice(input, editingDevice?.id)
      setData((current) => {
        if (current === null) {
          return current
        }
        const devices = editingDevice
          ? current.devices.map((device) => (device.id === savedDevice.id ? savedDevice : device))
          : [...current.devices, savedDevice].sort((a, b) => a.name.localeCompare(b.name))
        return { ...current, devices }
      })
      setFormOpen(false)
      setEditingDevice(null)
      setSuccessMessage(editingDevice ? 'Device changes saved.' : 'Device added.')
    } catch (error) {
      setMutationError(
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : 'Could not save this device.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleDeactivate = async (device: DeviceRecord) => {
    const confirmed = window.confirm(
      `Deactivate ${device.name}? Polling will stop, but the device and its history will be preserved.`,
    )
    if (!confirmed) {
      return
    }
    setDeactivatingId(device.id)
    setMutationError(null)
    setSuccessMessage(null)
    try {
      await deactivateDevice(device.id)
      setData((current) => {
        if (current === null) {
          return current
        }
        return {
          ...current,
          devices: current.devices.map((item) =>
            item.id === device.id ? { ...item, isActive: false } : item,
          ),
        }
      })
      setSuccessMessage(`${device.name} deactivated. You can reactivate it by editing the device.`)
    } catch (error) {
      setMutationError(
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : 'Could not deactivate this device.',
      )
    } finally {
      setDeactivatingId(null)
    }
  }

  if (loading) {
    return <LoadingState label="Loading devices" />
  }
  if (loadError !== null || data === null) {
    return (
      <ErrorState
        message={loadError ?? 'Device data is unavailable.'}
        onRetry={() => void loadData()}
        title="Could not load devices"
      />
    )
  }

  if (route.deviceId !== null) {
    const selectedDevice = data.devices.find((device) => device.id === route.deviceId)
    if (!selectedDevice) {
      return (
        <ErrorState
          message="This device is not available in your inventory."
          onRetry={() => navigateToHash('#devices')}
          title="Device not found"
        />
      )
    }
    return (
      <DeviceDetails
        key={selectedDevice.id}
        canManageDevices={canManageDevices}
        device={selectedDevice}
        interfaceId={route.interfaceId}
        onBack={() => navigateToHash('#devices')}
        onBackToDevice={() => navigateToHash(`#devices/${selectedDevice.id}`)}
        onEdit={() => {
          navigateToHash('#devices')
          openEditForm(selectedDevice)
        }}
        onSelectInterface={(interfaceId) => {
          navigateToHash(`#devices/${selectedDevice.id}/interfaces/${interfaceId}`)
        }}
      />
    )
  }

  return (
    <div className="device-management">
      <div className="device-management-toolbar">
        <label className="user-search">
          <Search aria-hidden="true" size={17} />
          <span className="sr-only">Filter devices</span>
          <input
            onChange={(event) => setSearch(event.currentTarget.value)}
            placeholder="Search devices, addresses, or sites"
            type="search"
            value={search}
          />
        </label>
        {canManageDevices && (
          <button
            className="button-primary user-add-button"
            disabled={data.sites.length === 0}
            onClick={openCreateForm}
            type="button"
          >
            <Plus aria-hidden="true" size={17} />
            Add device
          </button>
        )}
      </div>

      {canManageDevices && data.sites.length === 0 && (
        <p className="device-notice" role="status">
          Add an active site before registering devices.
        </p>
      )}
      {successMessage && <SuccessState>{successMessage}</SuccessState>}
      {mutationError && (
        <p className="user-form-error" role="alert">
          {mutationError}
        </p>
      )}

      {formOpen && (
        <DeviceForm
          device={editingDevice}
          onCancel={() => {
            setFormOpen(false)
            setEditingDevice(null)
            setMutationError(null)
          }}
          onSave={handleSave}
          saving={saving}
          sites={data.sites}
        />
      )}

      {filteredDevices.length === 0 ? (
        <EmptyState
          action={
            canManageDevices && data.sites.length > 0
              ? { label: 'Add device', onClick: openCreateForm }
              : undefined
          }
          description={
            data.devices.length === 0
              ? canManageDevices
                ? 'Register a device to start building your inventory.'
                : 'No devices have been added to your assigned sites.'
              : 'Try a different search term.'
          }
          icon={Router}
          title={data.devices.length === 0 ? 'No devices yet' : 'No devices match'}
        />
      ) : (
        <ul aria-label="Devices" className="device-card-list">
          {filteredDevices.map((device) => (
            <li className="device-card" key={device.id}>
              <div className="device-card-heading">
                <span aria-hidden="true" className="device-card-icon">
                  <Router size={19} />
                </span>
                <div className="device-card-name">
                  <h2>
                    <button
                      className="device-name-link"
                      onClick={() => {
                        navigateToHash(`#devices/${device.id}`)
                      }}
                      type="button"
                    >
                      {device.name}
                    </button>
                  </h2>
                  <p>{device.managementAddress}</p>
                </div>
                <span className={`user-status ${device.isActive ? 'is-active' : 'is-inactive'}`}>
                  {device.isActive ? 'Active' : 'Inactive'}
                </span>
              </div>
              <dl className="device-card-details">
                <div>
                  <dt>Site</dt>
                  <dd>{device.site.name}</dd>
                </div>
                <div>
                  <dt>SNMP</dt>
                  <dd>{`${device.snmpVersion.toUpperCase()} · UDP ${device.snmpPort}`}</dd>
                </div>
                <div>
                  <dt>Credentials</dt>
                  <dd>{credentialSummary(device)}</dd>
                </div>
                <div>
                  <dt>Description</dt>
                  <dd>{device.description || 'Not set'}</dd>
                </div>
              </dl>
              <div className="device-card-actions">
                {canManageDevices && (
                  <button
                    aria-label={`Edit ${device.name}`}
                    className="button-secondary"
                    onClick={() => openEditForm(device)}
                    type="button"
                  >
                    <Pencil aria-hidden="true" size={15} />
                    Edit
                  </button>
                )}
                {canManageDevices && device.isActive && (
                  <button
                    aria-label={`Deactivate ${device.name}`}
                    className="button-secondary"
                    disabled={deactivatingId !== null}
                    onClick={() => void handleDeactivate(device)}
                    type="button"
                  >
                    <Power aria-hidden="true" size={15} />
                    {deactivatingId === device.id ? 'Deactivating…' : 'Deactivate'}
                  </button>
                )}
                <button
                  aria-label={`View ${device.name}`}
                  className="button-secondary"
                  onClick={() => {
                    navigateToHash(`#devices/${device.id}`)
                  }}
                  type="button"
                >
                  <ArrowUpRight aria-hidden="true" size={15} />
                  Details
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

interface DeviceDetailsProps {
  canManageDevices: boolean
  device: DeviceRecord
  interfaceId: number | null
  onBack: () => void
  onBackToDevice: () => void
  onEdit: () => void
  onSelectInterface: (interfaceId: number) => void
}

function DeviceDetails({
  canManageDevices,
  device,
  interfaceId,
  onBack,
  onBackToDevice,
  onEdit,
  onSelectInterface,
}: DeviceDetailsProps) {
  const [overview, setOverview] = useState<DeviceOverview | null>(null)
  const [overviewLoading, setOverviewLoading] = useState(true)
  const [overviewError, setOverviewError] = useState<string | null>(null)
  const [range, setRange] = useState<HistoryRange>('1h')
  const [deviceHistory, setDeviceHistory] = useState<DeviceHistory | null>(null)
  const [deviceHistoryLoading, setDeviceHistoryLoading] = useState(true)
  const [deviceHistoryError, setDeviceHistoryError] = useState<string | null>(null)
  const [interfaceHistory, setInterfaceHistory] = useState<DeviceHistory | null>(null)
  const [interfaceHistoryLoading, setInterfaceHistoryLoading] = useState(false)
  const [interfaceHistoryError, setInterfaceHistoryError] = useState<string | null>(null)
  const overviewRequest = useRef(0)
  const deviceHistoryRequest = useRef(0)
  const interfaceHistoryRequest = useRef(0)
  const hasDeviceHistory = useRef(false)
  const hasInterfaceHistory = useRef(false)

  const loadOverview = useCallback(async () => {
    const requestId = ++overviewRequest.current
    setOverviewLoading(true)
    setOverviewError(null)
    try {
      const result = await getDeviceOverview(device.id)
      if (requestId === overviewRequest.current) {
        setOverview(result)
      }
    } catch (error) {
      if (requestId === overviewRequest.current) {
        setOverviewError(error instanceof Error ? error.message : 'Could not load device details.')
      }
    } finally {
      if (requestId === overviewRequest.current) {
        setOverviewLoading(false)
      }
    }
  }, [device.id])

  const loadDeviceHistory = useCallback(
    async (background = false) => {
      const requestId = ++deviceHistoryRequest.current
      if (!background || !hasDeviceHistory.current) {
        setDeviceHistoryLoading(true)
      }
      setDeviceHistoryError(null)
      try {
        const result = await getDeviceHistory(device.id, range)
        if (requestId === deviceHistoryRequest.current) {
          setDeviceHistory(result)
          hasDeviceHistory.current = true
        }
      } catch (error) {
        if (requestId === deviceHistoryRequest.current) {
          setDeviceHistoryError(error instanceof Error ? error.message : 'Could not load history.')
        }
      } finally {
        if (requestId === deviceHistoryRequest.current) {
          setDeviceHistoryLoading(false)
        }
      }
    },
    [device.id, range],
  )

  const loadInterfaceHistory = useCallback(
    async (background = false) => {
      if (interfaceId === null) {
        interfaceHistoryRequest.current += 1
        setInterfaceHistory(null)
        hasInterfaceHistory.current = false
        setInterfaceHistoryError(null)
        setInterfaceHistoryLoading(false)
        return
      }
      const requestId = ++interfaceHistoryRequest.current
      if (!background || !hasInterfaceHistory.current) {
        setInterfaceHistoryLoading(true)
      }
      setInterfaceHistoryError(null)
      try {
        const result = await getDeviceHistory(device.id, range, interfaceId)
        if (requestId === interfaceHistoryRequest.current) {
          setInterfaceHistory(result)
          hasInterfaceHistory.current = true
        }
      } catch (error) {
        if (requestId === interfaceHistoryRequest.current) {
          setInterfaceHistoryError(
            error instanceof Error ? error.message : 'Could not load interface history.',
          )
        }
      } finally {
        if (requestId === interfaceHistoryRequest.current) {
          setInterfaceHistoryLoading(false)
        }
      }
    },
    [device.id, interfaceId, range],
  )

  useEffect(() => {
    void loadOverview()
  }, [loadOverview])

  useEffect(() => {
    void loadDeviceHistory()
  }, [loadDeviceHistory])

  useEffect(() => {
    void loadInterfaceHistory()
  }, [loadInterfaceHistory])

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      void loadDeviceHistory(true)
      void loadInterfaceHistory(true)
    }, HISTORY_REFRESH_INTERVAL_MS)
    return () => window.clearInterval(intervalId)
  }, [loadDeviceHistory, loadInterfaceHistory])

  const selectedInterface = overview?.interfaces.find((item) => item.id === interfaceId) ?? null
  const currentDeviceState = latestSeriesValue(deviceHistory, 'deviceUp')
  const currentInterfaceState = latestSeriesValue(interfaceHistory, 'ifOperStatus')

  if (overviewLoading) {
    return <LoadingState label="Loading device details" />
  }
  if (overviewError !== null || overview === null) {
    return (
      <ErrorState
        message={overviewError ?? 'Device details are unavailable.'}
        onRetry={() => void loadOverview()}
        title="Could not load device details"
      />
    )
  }

  return (
    <div className="device-detail">
      <button className="button-secondary device-back-button" onClick={onBack} type="button">
        <ArrowLeft aria-hidden="true" size={16} />
        All devices
      </button>

      <section aria-labelledby="device-detail-title" className="device-detail-card">
        <div className="device-detail-heading">
          <div className="device-detail-title">
            <span aria-hidden="true" className="device-card-icon">
              <Router size={19} />
            </span>
            <div>
              <p className="eyebrow">{device.site.name}</p>
              <h2 id="device-detail-title">{device.name}</h2>
              <p>{device.managementAddress}</p>
            </div>
          </div>
          <div className="device-detail-actions">
            <span
              className={`user-status ${
                currentDeviceState === null
                  ? 'is-unknown'
                  : currentDeviceState === 1
                    ? 'is-active'
                    : 'is-inactive'
              }`}
              role="status"
            >
              {currentDeviceState === null
                ? 'No status data'
                : currentDeviceState === 1
                  ? 'Reachable'
                  : 'Unreachable'}
            </span>
            {canManageDevices && (
              <button className="button-secondary" onClick={onEdit} type="button">
                <Pencil aria-hidden="true" size={15} />
                Edit device
              </button>
            )}
          </div>
        </div>

        <dl className="device-overview-grid">
          <div>
            <dt>Site</dt>
            <dd>{device.site.name}</dd>
          </div>
          <div>
            <dt>Management address</dt>
            <dd>{device.managementAddress}</dd>
          </div>
          <div>
            <dt>SNMP</dt>
            <dd>{`${device.snmpVersion.toUpperCase()} · UDP ${device.snmpPort}`}</dd>
          </div>
          <div>
            <dt>Description</dt>
            <dd>{device.description || 'Not set'}</dd>
          </div>
        </dl>
      </section>

      <HistorySectionHeading range={range} onRangeChange={setRange} title="Device history" />
      {deviceHistoryLoading ? (
        <LoadingState label="Loading device history" />
      ) : deviceHistoryError !== null ? (
        <ErrorState
          message={deviceHistoryError}
          onRetry={() => void loadDeviceHistory()}
          title="Could not load device history"
        />
      ) : deviceHistory === null || deviceHistory.series.length === 0 ? (
        <EmptyState
          description="Device history appears after the poller has collected samples."
          title="No device history yet"
        />
      ) : (
        <HistoryCharts series={deviceHistory.series} />
      )}

      {interfaceId === null ? (
        <section aria-labelledby="interface-list-title" className="device-detail-section">
          <div className="device-section-heading">
            <div>
              <p className="eyebrow">Discovered inventory</p>
              <h3 id="interface-list-title">Interfaces</h3>
            </div>
            <span className="interface-count">
              {overview.interfaces.length}{' '}
              {overview.interfaces.length === 1 ? 'interface' : 'interfaces'}
            </span>
          </div>
          {overview.interfaces.length === 0 ? (
            <EmptyState
              description="Interfaces will appear after discovery completes for this device."
              title="No interfaces discovered"
            />
          ) : (
            <ul aria-label="Device interfaces" className="interface-list">
              {overview.interfaces.map((item) => (
                <li className="interface-card" key={item.id}>
                  <div className="interface-card-main">
                    <span aria-hidden="true" className="interface-index">
                      {item.ifIndex}
                    </span>
                    <div className="interface-card-name">
                      <h4>{item.name}</h4>
                      <p>{item.description || item.alias || `Interface ${item.ifIndex}`}</p>
                    </div>
                  </div>
                  <div className="interface-card-meta">
                    <span>{formatSpeed(item.speedBps)}</span>
                    {item.macAddress && <span>{item.macAddress}</span>}
                  </div>
                  <button
                    aria-label={`View interface ${item.name}`}
                    className="button-secondary interface-open-button"
                    onClick={() => onSelectInterface(item.id)}
                    type="button"
                  >
                    View history
                    <ArrowUpRight aria-hidden="true" size={15} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : (
        <section aria-labelledby="interface-detail-title" className="device-detail-section">
          <button
            className="button-secondary device-back-button"
            onClick={onBackToDevice}
            type="button"
          >
            <ArrowLeft aria-hidden="true" size={16} />
            Back to {device.name}
          </button>
          {selectedInterface ? (
            <>
              <div className="device-section-heading">
                <div>
                  <p className="eyebrow">Interface {selectedInterface.ifIndex}</p>
                  <h3 id="interface-detail-title">{selectedInterface.name}</h3>
                </div>
                <span
                  className={`user-status ${
                    currentInterfaceState === null
                      ? 'is-unknown'
                      : currentInterfaceState === 1
                        ? 'is-active'
                        : 'is-inactive'
                  }`}
                  role="status"
                >
                  {currentInterfaceState === null
                    ? 'No status data'
                    : currentInterfaceState === 1
                      ? 'Operational'
                      : 'Not operational'}
                </span>
              </div>
              <dl className="device-overview-grid interface-overview-grid">
                <div>
                  <dt>Description</dt>
                  <dd>{selectedInterface.description || 'Not set'}</dd>
                </div>
                <div>
                  <dt>Alias</dt>
                  <dd>{selectedInterface.alias || 'Not set'}</dd>
                </div>
                <div>
                  <dt>Speed</dt>
                  <dd>{formatSpeed(selectedInterface.speedBps)}</dd>
                </div>
                <div>
                  <dt>MAC address</dt>
                  <dd>{selectedInterface.macAddress || 'Not set'}</dd>
                </div>
              </dl>
              <HistorySectionHeading
                range={range}
                onRangeChange={setRange}
                title="Interface history"
              />
              {interfaceHistoryLoading ? (
                <LoadingState label="Loading interface history" />
              ) : interfaceHistoryError !== null ? (
                <ErrorState
                  message={interfaceHistoryError}
                  onRetry={() => void loadInterfaceHistory()}
                  title="Could not load interface history"
                />
              ) : interfaceHistory === null || interfaceHistory.series.length === 0 ? (
                <EmptyState
                  description="Traffic and status history appears after the poller has collected samples."
                  title="No interface history yet"
                />
              ) : (
                <HistoryCharts series={interfaceHistory.series} />
              )}
            </>
          ) : (
            <ErrorState
              message="This interface is not part of the selected device."
              onRetry={onBackToDevice}
              title="Interface not found"
            />
          )}
        </section>
      )}
    </div>
  )
}

function latestSeriesValue(history: DeviceHistory | null, metric: string): number | null {
  const series = history?.series.find((item) => item.metric === metric)
  return series?.points.at(-1)?.value ?? null
}

function formatSpeed(speedBps: number | null): string {
  if (speedBps === null || speedBps <= 0) {
    return 'Speed not reported'
  }
  const units = ['bps', 'Kbps', 'Mbps', 'Gbps', 'Tbps']
  let value = speedBps
  let unitIndex = 0
  while (value >= 1000 && unitIndex < units.length - 1) {
    value /= 1000
    unitIndex += 1
  }
  return `${Number(value.toFixed(2))} ${units[unitIndex]}`
}

function HistorySectionHeading({
  range,
  onRangeChange,
  title,
}: {
  range: HistoryRange
  onRangeChange: (range: HistoryRange) => void
  title: string
}) {
  return (
    <div className="history-section-heading">
      <h3>{title}</h3>
      <label className="history-range-picker">
        Range
        <select
          onChange={(event) => {
            const value = event.currentTarget.value
            if (value === '1h' || value === '6h' || value === '24h') {
              onRangeChange(value)
            }
          }}
          value={range}
        >
          <option value="1h">Last hour</option>
          <option value="6h">Last 6 hours</option>
          <option value="24h">Last 24 hours</option>
        </select>
      </label>
    </div>
  )
}

function HistoryCharts({ series }: { series: HistorySeries[] }) {
  return (
    <div className="history-chart-grid">
      {series.map((item) => (
        <HistoryChart key={item.metric} series={item} />
      ))}
    </div>
  )
}

function HistoryChart({ series }: { series: HistorySeries }) {
  const values = series.points.map((point) => point.value)
  let minimum = series.unit === '°C' ? Math.min(...values) : Math.min(0, ...values)
  let maximum = Math.max(...values)
  if (maximum === minimum) {
    if (series.unit === '°C') {
      minimum -= 1
    }
    maximum += 1
  }
  const width = 640
  const height = 220
  const left = 42
  const right = 624
  const top = 18
  const bottom = 174
  const range = maximum - minimum
  const points = series.points
    .map((point, index) => {
      const x = left + (index / Math.max(1, series.points.length - 1)) * (right - left)
      const y = bottom - ((point.value - minimum) / range) * (bottom - top)
      return `${x.toFixed(2)},${y.toFixed(2)}`
    })
    .join(' ')
  const singlePoint = series.points.length === 1 ? series.points[0] : null
  const singlePointY =
    singlePoint === null ? 0 : bottom - ((singlePoint.value - minimum) / range) * (bottom - top)
  const firstPoint = series.points[0]
  const lastPoint = series.points.at(-1)
  const latest = lastPoint
    ? `${lastPoint.value.toFixed(2)} ${series.unit}`
    : `No ${series.unit} data`

  return (
    <figure className="history-chart">
      <figcaption className="history-chart-caption">
        <span>
          <strong>{series.label}</strong>
          <span>{series.unit}</span>
        </span>
        <strong>{latest}</strong>
      </figcaption>
      <svg
        aria-label={`${series.label} history chart`}
        className="history-chart-svg"
        data-metric={series.metric}
        role="img"
        viewBox={`0 0 ${width} ${height}`}
      >
        <line className="history-grid-line" x1={left} x2={right} y1={top} y2={top} />
        <line className="history-grid-line" x1={left} x2={right} y1={bottom} y2={bottom} />
        <text className="history-axis-label" textAnchor="end" x={left - 7} y={top + 4}>
          {maximum.toFixed(1)}
        </text>
        <text className="history-axis-label" textAnchor="end" x={left - 7} y={bottom + 4}>
          {minimum.toFixed(1)}
        </text>
        <polyline className="history-chart-line" fill="none" points={points} />
        {singlePoint && (
          <circle className="history-chart-point" cx={left} cy={singlePointY} r="3.5" />
        )}
        <text className="history-axis-label" textAnchor="start" x={left} y={height - 10}>
          {firstPoint ? formatObservedAt(firstPoint.observedAt) : ''}
        </text>
        <text className="history-axis-label" textAnchor="end" x={right} y={height - 10}>
          {lastPoint ? formatObservedAt(lastPoint.observedAt) : ''}
        </text>
      </svg>
    </figure>
  )
}

function formatObservedAt(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

interface DeviceFormProps {
  device: DeviceRecord | null
  onCancel: () => void
  onSave: (input: DeviceInput) => Promise<void>
  saving: boolean
  sites: SiteOption[]
}

function DeviceForm({ device, onCancel, onSave, saving, sites }: DeviceFormProps) {
  const [name, setName] = useState(device?.name ?? '')
  const [siteId, setSiteId] = useState(String(device?.site.id ?? sites[0]?.id ?? ''))
  const [managementAddress, setManagementAddress] = useState(device?.managementAddress ?? '')
  const [snmpVersion, setSnmpVersion] = useState<DeviceInput['snmpVersion']>(
    device?.snmpVersion ?? 'v2c',
  )
  const [snmpPort, setSnmpPort] = useState(String(device?.snmpPort ?? 161))
  const [snmpCommunity, setSnmpCommunity] = useState('')
  const [snmpUsername, setSnmpUsername] = useState(device?.snmpUsername ?? '')
  const [snmpAuthProtocol, setSnmpAuthProtocol] = useState(device?.snmpAuthProtocol ?? '')
  const [snmpAuthKey, setSnmpAuthKey] = useState('')
  const [snmpPrivacyProtocol, setSnmpPrivacyProtocol] = useState(device?.snmpPrivacyProtocol ?? '')
  const [snmpPrivacyKey, setSnmpPrivacyKey] = useState('')
  const [description, setDescription] = useState(device?.description ?? '')
  const [isActive, setIsActive] = useState(device?.isActive ?? true)
  const [pendingInput, setPendingInput] = useState<DeviceInput | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const reviewChangesButton = useRef<HTMLButtonElement>(null)
  const reviewDetailsButton = useRef<HTMLButtonElement>(null)
  const confirmButton = useRef<HTMLButtonElement>(null)
  const confirmationWasOpen = useRef(false)

  useEffect(() => {
    if (pendingInput !== null) {
      confirmationWasOpen.current = true
      reviewDetailsButton.current?.focus()
    } else if (confirmationWasOpen.current) {
      confirmationWasOpen.current = false
      reviewChangesButton.current?.focus()
    }
  }, [pendingInput])

  const handleConfirmationKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Escape' && !saving) {
      event.preventDefault()
      setPendingInput(null)
      return
    }
    if (
      event.key === 'Tab' &&
      event.shiftKey &&
      document.activeElement === reviewDetailsButton.current
    ) {
      event.preventDefault()
      confirmButton.current?.focus()
    } else if (
      event.key === 'Tab' &&
      !event.shiftKey &&
      document.activeElement === confirmButton.current
    ) {
      event.preventDefault()
      reviewDetailsButton.current?.focus()
    }
  }

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    if (snmpVersion === 'v2c' && !device?.hasSnmpCommunity && !snmpCommunity) {
      setFormError('Enter an SNMP community string before continuing.')
      return
    }
    if (snmpVersion === 'v3' && !snmpUsername) {
      setFormError('Enter an SNMPv3 username before continuing.')
      return
    }

    const input: DeviceInput = {
      siteId: Number(siteId),
      name,
      managementAddress,
      snmpVersion,
      snmpPort: Number(snmpPort),
      snmpUsername,
      snmpAuthProtocol,
      snmpPrivacyProtocol,
      description,
      isActive,
    }
    if (snmpVersion === 'v2c' && snmpCommunity) {
      input.snmpCommunity = snmpCommunity
    }
    if (snmpAuthKey) {
      input.snmpAuthKey = snmpAuthKey
    }
    if (snmpPrivacyKey) {
      input.snmpPrivacyKey = snmpPrivacyKey
    }
    setPendingInput(input)
  }

  if (pendingInput !== null) {
    return (
      <div className="device-confirmation-backdrop">
        <section
          aria-describedby="device-confirmation-description"
          aria-labelledby="device-confirmation-title"
          aria-modal="true"
          className="device-confirmation feedback-card"
          onKeyDown={handleConfirmationKeyDown}
          role="alertdialog"
        >
          <p className="eyebrow">Confirm device changes</p>
          <h2 id="device-confirmation-title">
            {device ? 'Save changes to this device?' : 'Add this device?'}
          </h2>
          <p id="device-confirmation-description">
            {pendingInput.name} at {pendingInput.managementAddress} will be assigned to{' '}
            {sites.find((site) => site.id === pendingInput.siteId)?.name ?? 'the selected site'}.
            Credentials are encrypted before they are stored.
          </p>
          <div className="device-form-actions">
            <button
              className="button-secondary"
              disabled={saving}
              onClick={() => setPendingInput(null)}
              ref={reviewDetailsButton}
              type="button"
            >
              Review details
            </button>
            <button
              className="button-primary"
              disabled={saving}
              onClick={() => void onSave(pendingInput)}
              ref={confirmButton}
              type="button"
            >
              {saving ? 'Saving…' : device ? 'Confirm changes' : 'Confirm and add'}
            </button>
          </div>
        </section>
      </div>
    )
  }

  return (
    <form className="device-form user-form feedback-card" onSubmit={submit}>
      <div className="user-form-heading">
        <div>
          <p className="eyebrow">Inventory details</p>
          <h2>{device ? 'Edit device' : 'Add device'}</h2>
        </div>
        <button
          aria-label="Cancel device editing"
          className="icon-button"
          onClick={onCancel}
          type="button"
        >
          ×
        </button>
      </div>

      {formError && (
        <p className="user-form-error" role="alert">
          {formError}
        </p>
      )}

      <div className="device-form-grid">
        <label>
          Device name
          <input
            maxLength={120}
            onChange={(event) => setName(event.currentTarget.value)}
            required
            value={name}
          />
        </label>
        <label>
          Site
          <select
            onChange={(event) => setSiteId(event.currentTarget.value)}
            required
            value={siteId}
          >
            {sites.map((site) => (
              <option key={site.id} value={site.id}>
                {site.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Management address
          <input
            autoComplete="off"
            inputMode="url"
            onChange={(event) => setManagementAddress(event.currentTarget.value)}
            placeholder="192.0.2.10"
            required
            value={managementAddress}
          />
        </label>
        <label>
          SNMP version
          <select
            onChange={(event) => {
              const value = event.currentTarget.value
              if (value === 'v2c' || value === 'v3') {
                setSnmpVersion(value)
              }
            }}
            value={snmpVersion}
          >
            <option value="v2c">SNMPv2c</option>
            <option value="v3">SNMPv3</option>
          </select>
        </label>
        <label>
          SNMP port
          <input
            max={65535}
            min={1}
            onChange={(event) => setSnmpPort(event.currentTarget.value)}
            required
            type="number"
            value={snmpPort}
          />
        </label>
        <label className="device-active-toggle">
          <input
            checked={isActive}
            onChange={(event) => setIsActive(event.currentTarget.checked)}
            type="checkbox"
          />
          Device active
        </label>
      </div>

      <fieldset className="device-credentials">
        <legend>{snmpVersion === 'v2c' ? 'SNMPv2c credentials' : 'SNMPv3 credentials'}</legend>
        {snmpVersion === 'v2c' ? (
          <label>
            Community string
            <input
              autoComplete="off"
              onChange={(event) => setSnmpCommunity(event.currentTarget.value)}
              placeholder={device?.hasSnmpCommunity ? 'Leave blank to keep the current value' : ''}
              required={!device?.hasSnmpCommunity}
              type="password"
              value={snmpCommunity}
            />
            {device?.hasSnmpCommunity && (
              <span className="field-help">Leave blank to keep the current community string.</span>
            )}
          </label>
        ) : (
          <div className="device-form-grid">
            <label>
              Username
              <input
                autoComplete="off"
                maxLength={150}
                onChange={(event) => setSnmpUsername(event.currentTarget.value)}
                required
                value={snmpUsername}
              />
            </label>
            <label>
              Authentication protocol
              <input
                maxLength={16}
                onChange={(event) => setSnmpAuthProtocol(event.currentTarget.value)}
                placeholder="sha256"
                value={snmpAuthProtocol}
              />
            </label>
            <label>
              Authentication key
              <input
                autoComplete="new-password"
                onChange={(event) => setSnmpAuthKey(event.currentTarget.value)}
                placeholder={device?.hasSnmpAuthKey ? 'Leave blank to keep the current value' : ''}
                type="password"
                value={snmpAuthKey}
              />
              {device?.hasSnmpAuthKey && (
                <span className="field-help">
                  Leave blank to keep the current authentication key.
                </span>
              )}
            </label>
            <label>
              Privacy protocol
              <input
                maxLength={16}
                onChange={(event) => setSnmpPrivacyProtocol(event.currentTarget.value)}
                placeholder="aes128"
                value={snmpPrivacyProtocol}
              />
            </label>
            <label>
              Privacy key
              <input
                autoComplete="new-password"
                onChange={(event) => setSnmpPrivacyKey(event.currentTarget.value)}
                placeholder={
                  device?.hasSnmpPrivacyKey ? 'Leave blank to keep the current value' : ''
                }
                type="password"
                value={snmpPrivacyKey}
              />
              {device?.hasSnmpPrivacyKey && (
                <span className="field-help">Leave blank to keep the current privacy key.</span>
              )}
            </label>
          </div>
        )}
      </fieldset>

      <label>
        Description
        <textarea
          onChange={(event) => setDescription(event.currentTarget.value)}
          rows={3}
          value={description}
        />
      </label>

      <div className="device-form-actions">
        <button className="button-secondary" onClick={onCancel} type="button">
          Cancel
        </button>
        <button
          className="button-primary"
          disabled={saving}
          ref={reviewChangesButton}
          type="submit"
        >
          Review changes
        </button>
      </div>
    </form>
  )
}
