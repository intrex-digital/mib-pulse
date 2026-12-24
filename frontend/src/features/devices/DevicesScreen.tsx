import { Pencil, Plus, Router, Search } from 'lucide-react'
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
  type DeviceInput,
  type DeviceManagementData,
  type DeviceRecord,
  getDeviceManagementData,
  type SiteOption,
  saveDevice,
} from '../../services/api'

interface DevicesScreenProps {
  canManageDevices: boolean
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
                  <h2>{device.name}</h2>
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
              {canManageDevices && (
                <button
                  aria-label={`Edit ${device.name}`}
                  className="button-secondary device-edit-button"
                  onClick={() => openEditForm(device)}
                  type="button"
                >
                  <Pencil aria-hidden="true" size={15} />
                  Edit
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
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
