interface UserSummary {
  id: number
  username: string
  email: string
  firstName: string
  lastName: string
  role: string
  roleLabel: string
}

export interface SessionUser extends UserSummary {
  canManageUsers: boolean
  canManageSystem: boolean
  canViewDevices: boolean
  canManageDevices: boolean
  canViewAlerts: boolean
  canManageAlerts: boolean
}

export type ServiceHealthStatus = 'healthy' | 'unhealthy' | 'disabled'

export interface ServiceHealthRecord {
  name: string
  label: string
  status: ServiceHealthStatus
  lastSeenAt: string | null
}

export interface SystemHealthSummary {
  checkedAt: string
  overallStatus: 'healthy' | 'degraded'
  services: ServiceHealthRecord[]
}

export interface TelegramLinkStatus {
  isConfigured: boolean
  isLinked: boolean
  linkedAt: string | null
}

export interface TelegramLink {
  linkUrl: string
  expiresAt: string
}

export interface SiteOption {
  id: number
  name: string
  isActive: boolean
}

export interface DeviceRecord {
  id: number
  name: string
  site: SiteOption
  managementAddress: string
  snmpVersion: 'v2c' | 'v3'
  snmpPort: number
  snmpUsername: string
  snmpAuthProtocol: string
  snmpPrivacyProtocol: string
  description: string
  isActive: boolean
  hasSnmpCommunity: boolean
  hasSnmpAuthKey: boolean
  hasSnmpPrivacyKey: boolean
  createdAt: string
  updatedAt: string
}

export interface DeviceManagementData {
  devices: DeviceRecord[]
  sites: SiteOption[]
}

export interface InterfaceRecord {
  id: number
  ifIndex: number
  name: string
  description: string
  alias: string
  ifType: number | null
  speedBps: number | null
  macAddress: string
}

export interface DeviceOverview {
  device: DeviceRecord
  interfaces: InterfaceRecord[]
}

export type HistoryRange = '1h' | '6h' | '24h'

export interface HistoryPoint {
  observedAt: string
  value: number
}

export interface HistorySeries {
  metric: string
  label: string
  unit: string
  points: HistoryPoint[]
}

export interface DeviceHistory {
  range: HistoryRange
  series: HistorySeries[]
}

export type AlertState = 'open' | 'acknowledged' | 'resolved'

export interface AlertRecord {
  id: number
  title: string
  message: string
  siteName: string
  deviceName: string | null
  interfaceName: string | null
  severity: string
  state: AlertState
  triggeredAt: string
}

export interface DashboardAlert {
  id: number
  title: string
  siteName: string
  deviceName: string | null
  interfaceName: string | null
  severity: string
  state: AlertState
  triggeredAt: string
}

export interface DashboardSummary {
  updatedAt: string
  devices: {
    total: number
    online: number
    offline: number
    unknown: number
  } | null
  alerts: {
    open: number
    acknowledged: number
    recent: DashboardAlert[]
  } | null
}

export interface AlertHistoryEntry {
  id: number
  fromState: AlertState | ''
  toState: AlertState
  occurredAt: string
  actorUsername: string | null
  message: string
}

export interface DeviceInput {
  siteId: number
  name: string
  managementAddress: string
  snmpVersion: 'v2c' | 'v3'
  snmpPort: number
  snmpUsername: string
  snmpAuthProtocol: string
  snmpPrivacyProtocol: string
  description: string
  isActive: boolean
  snmpCommunity?: string
  snmpAuthKey?: string
  snmpPrivacyKey?: string
}

export interface ManagedUser extends UserSummary {
  sites: SiteOption[]
  isActive: boolean
  lastLogin: string | null
  dateJoined: string
}

export interface RoleOption {
  value: string
  label: string
}

export interface UserManagementData {
  users: ManagedUser[]
  roles: RoleOption[]
  sites: SiteOption[]
}

export interface UserInput {
  username: string
  email: string
  firstName: string
  lastName: string
  role: string
  siteIds: number[]
  isActive: boolean
  password?: string
  passwordConfirmation?: string
}

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function collectMessages(value: unknown): string[] {
  if (typeof value === 'string') {
    return [value]
  }
  if (Array.isArray(value)) {
    return value.flatMap(collectMessages)
  }
  if (isRecord(value)) {
    return Object.values(value).flatMap(collectMessages)
  }
  return []
}

async function requestJson(path: string, init: RequestInit = {}): Promise<unknown> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      cache: 'no-store',
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...init.headers,
      },
    })
  } catch (error) {
    if (error instanceof TypeError) {
      throw new ApiError('Unable to reach the server. Check your connection and try again.', 0)
    }
    throw error
  }

  let payload: unknown = null
  if (response.status !== 204) {
    const body = await response.text()
    if (body) {
      try {
        payload = JSON.parse(body)
      } catch (error) {
        if (!(error instanceof SyntaxError)) {
          throw error
        }
        if (response.ok) {
          throw new ApiError('The server returned an invalid response.', response.status)
        }
      }
    }
  }

  if (!response.ok) {
    const messages = collectMessages(isRecord(payload) ? (payload.detail ?? payload) : payload)
    throw new ApiError(
      messages.join(' ') || `The request failed (${response.status}).`,
      response.status,
    )
  }
  return payload
}

function requireRecord(value: unknown, description: string): Record<string, unknown> {
  if (!isRecord(value)) {
    throw new ApiError(`The server returned invalid ${description} data.`, 502)
  }
  return value
}

function parseSessionUser(payload: unknown): SessionUser {
  const user = requireRecord(requireRecord(payload, 'session').user, 'session user')
  if (
    typeof user.id !== 'number' ||
    typeof user.username !== 'string' ||
    typeof user.email !== 'string' ||
    typeof user.firstName !== 'string' ||
    typeof user.lastName !== 'string' ||
    typeof user.role !== 'string' ||
    typeof user.roleLabel !== 'string' ||
    typeof user.canManageUsers !== 'boolean' ||
    typeof user.canManageSystem !== 'boolean' ||
    typeof user.canViewDevices !== 'boolean' ||
    typeof user.canManageDevices !== 'boolean' ||
    typeof user.canViewAlerts !== 'boolean' ||
    typeof user.canManageAlerts !== 'boolean'
  ) {
    throw new ApiError('The server returned invalid session user data.', 502)
  }
  return {
    id: user.id,
    username: user.username,
    email: user.email,
    firstName: user.firstName,
    lastName: user.lastName,
    role: user.role,
    roleLabel: user.roleLabel,
    canManageUsers: user.canManageUsers,
    canManageSystem: user.canManageSystem,
    canViewDevices: user.canViewDevices,
    canManageDevices: user.canManageDevices,
    canViewAlerts: user.canViewAlerts,
    canManageAlerts: user.canManageAlerts,
  }
}

function parseSite(value: unknown): SiteOption {
  const site = requireRecord(value, 'site')
  if (
    typeof site.id !== 'number' ||
    typeof site.name !== 'string' ||
    typeof site.isActive !== 'boolean'
  ) {
    throw new ApiError('The server returned invalid site data.', 502)
  }
  return { id: site.id, name: site.name, isActive: site.isActive }
}

function parseManagedUser(value: unknown): ManagedUser {
  const user = requireRecord(value, 'user')
  if (
    typeof user.id !== 'number' ||
    typeof user.username !== 'string' ||
    typeof user.email !== 'string' ||
    typeof user.firstName !== 'string' ||
    typeof user.lastName !== 'string' ||
    typeof user.role !== 'string' ||
    typeof user.roleLabel !== 'string' ||
    typeof user.isActive !== 'boolean' ||
    (user.lastLogin !== null && typeof user.lastLogin !== 'string') ||
    typeof user.dateJoined !== 'string' ||
    !Array.isArray(user.sites)
  ) {
    throw new ApiError('The server returned invalid user data.', 502)
  }
  return {
    id: user.id,
    username: user.username,
    email: user.email,
    firstName: user.firstName,
    lastName: user.lastName,
    role: user.role,
    roleLabel: user.roleLabel,
    sites: user.sites.map(parseSite),
    isActive: user.isActive,
    lastLogin: user.lastLogin,
    dateJoined: user.dateJoined,
  }
}

function parseDevice(value: unknown): DeviceRecord {
  const device = requireRecord(value, 'device')
  if (
    typeof device.id !== 'number' ||
    typeof device.name !== 'string' ||
    typeof device.managementAddress !== 'string' ||
    (device.snmpVersion !== 'v2c' && device.snmpVersion !== 'v3') ||
    typeof device.snmpPort !== 'number' ||
    typeof device.snmpUsername !== 'string' ||
    typeof device.snmpAuthProtocol !== 'string' ||
    typeof device.snmpPrivacyProtocol !== 'string' ||
    typeof device.description !== 'string' ||
    typeof device.isActive !== 'boolean' ||
    typeof device.hasSnmpCommunity !== 'boolean' ||
    typeof device.hasSnmpAuthKey !== 'boolean' ||
    typeof device.hasSnmpPrivacyKey !== 'boolean' ||
    typeof device.createdAt !== 'string' ||
    typeof device.updatedAt !== 'string'
  ) {
    throw new ApiError('The server returned invalid device data.', 502)
  }
  return {
    id: device.id,
    name: device.name,
    site: parseSite(device.site),
    managementAddress: device.managementAddress,
    snmpVersion: device.snmpVersion,
    snmpPort: device.snmpPort,
    snmpUsername: device.snmpUsername,
    snmpAuthProtocol: device.snmpAuthProtocol,
    snmpPrivacyProtocol: device.snmpPrivacyProtocol,
    description: device.description,
    isActive: device.isActive,
    hasSnmpCommunity: device.hasSnmpCommunity,
    hasSnmpAuthKey: device.hasSnmpAuthKey,
    hasSnmpPrivacyKey: device.hasSnmpPrivacyKey,
    createdAt: device.createdAt,
    updatedAt: device.updatedAt,
  }
}

function parseInterface(value: unknown): InterfaceRecord {
  const iface = requireRecord(value, 'interface')
  if (
    typeof iface.id !== 'number' ||
    typeof iface.ifIndex !== 'number' ||
    typeof iface.name !== 'string' ||
    typeof iface.description !== 'string' ||
    typeof iface.alias !== 'string' ||
    (iface.ifType !== null && typeof iface.ifType !== 'number') ||
    (iface.speedBps !== null && typeof iface.speedBps !== 'number') ||
    typeof iface.macAddress !== 'string'
  ) {
    throw new ApiError('The server returned invalid interface data.', 502)
  }
  return {
    id: iface.id,
    ifIndex: iface.ifIndex,
    name: iface.name,
    description: iface.description,
    alias: iface.alias,
    ifType: iface.ifType,
    speedBps: iface.speedBps,
    macAddress: iface.macAddress,
  }
}

function parseHistoryRange(value: unknown): HistoryRange {
  if (value === '1h' || value === '6h' || value === '24h') {
    return value
  }
  throw new ApiError('The server returned an invalid history range.', 502)
}

function parseHistory(value: unknown): DeviceHistory {
  const history = requireRecord(value, 'history')
  if (!Array.isArray(history.series)) {
    throw new ApiError('The server returned invalid history data.', 502)
  }
  const series = history.series.map((value) => {
    const item = requireRecord(value, 'metric series')
    if (
      typeof item.metric !== 'string' ||
      typeof item.label !== 'string' ||
      typeof item.unit !== 'string' ||
      !Array.isArray(item.points) ||
      item.points.length === 0
    ) {
      throw new ApiError('The server returned invalid metric series data.', 502)
    }
    const points = item.points.map((value) => {
      const point = requireRecord(value, 'history point')
      if (
        typeof point.observedAt !== 'string' ||
        !Number.isFinite(Date.parse(point.observedAt)) ||
        typeof point.value !== 'number' ||
        !Number.isFinite(point.value)
      ) {
        throw new ApiError('The server returned invalid history point data.', 502)
      }
      return { observedAt: point.observedAt, value: point.value }
    })
    return { metric: item.metric, label: item.label, unit: item.unit, points }
  })
  return { range: parseHistoryRange(history.range), series }
}

function parseAlert(value: unknown): AlertRecord {
  const alert = requireRecord(value, 'alert')
  if (
    typeof alert.id !== 'number' ||
    typeof alert.title !== 'string' ||
    typeof alert.message !== 'string' ||
    typeof alert.siteName !== 'string' ||
    (alert.deviceName !== null && typeof alert.deviceName !== 'string') ||
    (alert.interfaceName !== null && typeof alert.interfaceName !== 'string') ||
    typeof alert.severity !== 'string' ||
    !isAlertState(alert.state) ||
    typeof alert.triggeredAt !== 'string' ||
    !Number.isFinite(Date.parse(alert.triggeredAt))
  ) {
    throw new ApiError('The server returned invalid alert data.', 502)
  }
  return {
    id: alert.id,
    title: alert.title,
    message: alert.message,
    siteName: alert.siteName,
    deviceName: alert.deviceName,
    interfaceName: alert.interfaceName,
    severity: alert.severity,
    state: alert.state,
    triggeredAt: alert.triggeredAt,
  }
}

function parseDashboardAlert(value: unknown): DashboardAlert {
  const alert = requireRecord(value, 'dashboard alert')
  if (
    typeof alert.id !== 'number' ||
    !Number.isInteger(alert.id) ||
    alert.id < 1 ||
    typeof alert.title !== 'string' ||
    typeof alert.siteName !== 'string' ||
    (alert.deviceName !== null && typeof alert.deviceName !== 'string') ||
    (alert.interfaceName !== null && typeof alert.interfaceName !== 'string') ||
    typeof alert.severity !== 'string' ||
    !isAlertState(alert.state) ||
    typeof alert.triggeredAt !== 'string' ||
    !Number.isFinite(Date.parse(alert.triggeredAt))
  ) {
    throw new ApiError('The server returned invalid dashboard alert data.', 502)
  }
  return {
    id: alert.id,
    title: alert.title,
    siteName: alert.siteName,
    deviceName: alert.deviceName,
    interfaceName: alert.interfaceName,
    severity: alert.severity,
    state: alert.state,
    triggeredAt: alert.triggeredAt,
  }
}

function parseDashboardCount(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0) {
    throw new ApiError(`The server returned an invalid dashboard ${label}.`, 502)
  }
  return value
}

function parseDashboardSummary(value: unknown): DashboardSummary {
  const summary = requireRecord(value, 'dashboard summary')
  if (typeof summary.updatedAt !== 'string' || !Number.isFinite(Date.parse(summary.updatedAt))) {
    throw new ApiError('The server returned an invalid dashboard update time.', 502)
  }

  let devices: DashboardSummary['devices'] = null
  if (summary.devices !== null) {
    const deviceCounts = requireRecord(summary.devices, 'dashboard device summary')
    devices = {
      total: parseDashboardCount(deviceCounts.total, 'device total'),
      online: parseDashboardCount(deviceCounts.online, 'online device count'),
      offline: parseDashboardCount(deviceCounts.offline, 'offline device count'),
      unknown: parseDashboardCount(deviceCounts.unknown, 'unknown device count'),
    }
    if (devices.online + devices.offline + devices.unknown !== devices.total) {
      throw new ApiError('The server returned inconsistent dashboard device counts.', 502)
    }
  }

  let alerts: DashboardSummary['alerts'] = null
  if (summary.alerts !== null) {
    const alertSummary = requireRecord(summary.alerts, 'dashboard alert summary')
    if (!Array.isArray(alertSummary.recent)) {
      throw new ApiError('The server returned invalid dashboard recent alerts.', 502)
    }
    alerts = {
      open: parseDashboardCount(alertSummary.open, 'open alert count'),
      acknowledged: parseDashboardCount(alertSummary.acknowledged, 'acknowledged alert count'),
      recent: alertSummary.recent.map(parseDashboardAlert),
    }
  }
  return { updatedAt: summary.updatedAt, devices, alerts }
}

function isAlertState(value: unknown): value is AlertState {
  return value === 'open' || value === 'acknowledged' || value === 'resolved'
}

function parseAlertHistoryEntry(value: unknown): AlertHistoryEntry {
  const entry = requireRecord(value, 'alert history entry')
  if (
    typeof entry.id !== 'number' ||
    !Number.isInteger(entry.id) ||
    entry.id < 1 ||
    (entry.fromState !== '' && !isAlertState(entry.fromState)) ||
    !isAlertState(entry.toState) ||
    typeof entry.occurredAt !== 'string' ||
    !Number.isFinite(Date.parse(entry.occurredAt)) ||
    (entry.actorUsername !== null && typeof entry.actorUsername !== 'string') ||
    typeof entry.message !== 'string'
  ) {
    throw new ApiError('The server returned invalid alert history data.', 502)
  }
  return {
    id: entry.id,
    fromState: entry.fromState,
    toState: entry.toState,
    occurredAt: entry.occurredAt,
    actorUsername: entry.actorUsername,
    message: entry.message,
  }
}

function parseServiceHealth(value: unknown): ServiceHealthRecord {
  const service = requireRecord(value, 'service health')
  if (
    typeof service.name !== 'string' ||
    typeof service.label !== 'string' ||
    (service.status !== 'healthy' &&
      service.status !== 'unhealthy' &&
      service.status !== 'disabled') ||
    (service.lastSeenAt !== null &&
      (typeof service.lastSeenAt !== 'string' || !Number.isFinite(Date.parse(service.lastSeenAt))))
  ) {
    throw new ApiError('The server returned invalid service health data.', 502)
  }
  return {
    name: service.name,
    label: service.label,
    status: service.status,
    lastSeenAt: service.lastSeenAt,
  }
}

export async function getSystemHealth(): Promise<SystemHealthSummary> {
  const health = requireRecord(await requestJson('/api/system/health/'), 'system health')
  if (
    typeof health.checkedAt !== 'string' ||
    !Number.isFinite(Date.parse(health.checkedAt)) ||
    (health.overallStatus !== 'healthy' && health.overallStatus !== 'degraded') ||
    !Array.isArray(health.services)
  ) {
    throw new ApiError('The server returned invalid system health data.', 502)
  }
  return {
    checkedAt: health.checkedAt,
    overallStatus: health.overallStatus,
    services: health.services.map(parseServiceHealth),
  }
}

export async function getAlerts(state?: AlertState): Promise<AlertRecord[]> {
  const query = state ? `?state=${encodeURIComponent(state)}` : ''
  const payload = requireRecord(await requestJson(`/api/alerts/${query}`), 'alert list')
  if (!Array.isArray(payload.alerts)) {
    throw new ApiError('The server returned invalid alert list data.', 502)
  }
  return payload.alerts.map(parseAlert)
}

export async function getDashboardSummary(): Promise<DashboardSummary> {
  return parseDashboardSummary(await requestJson('/api/dashboard/'))
}

export async function getAlertHistory(alertId: number): Promise<AlertHistoryEntry[]> {
  const payload = requireRecord(
    await requestJson(`/api/alerts/${alertId}/history/`),
    'alert history',
  )
  if (!Array.isArray(payload.history)) {
    throw new ApiError('The server returned invalid alert history data.', 502)
  }
  return payload.history.map(parseAlertHistoryEntry)
}

export async function acknowledgeAlert(alertId: number): Promise<AlertRecord> {
  return parseAlert(await postJson(`/api/alerts/${alertId}/acknowledge/`, {}))
}

export async function getSessionUser(): Promise<SessionUser> {
  return parseSessionUser(await requestJson('/api/auth/session/'))
}

export async function getCsrfToken(): Promise<string> {
  const payload = requireRecord(await requestJson('/api/auth/csrf/'), 'CSRF token')
  if (typeof payload.csrfToken !== 'string' || payload.csrfToken.length === 0) {
    throw new ApiError('The server did not provide a CSRF token.', 502)
  }
  return payload.csrfToken
}

async function postJson(path: string, payload: unknown): Promise<unknown> {
  const csrfToken = await getCsrfToken()
  return requestJson(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': csrfToken,
    },
    body: JSON.stringify(payload),
  })
}

export async function signIn(
  identifier: string,
  password: string,
): Promise<{ totpRequired: boolean }> {
  const response = requireRecord(
    await postJson('/api/auth/login/', { identifier, password }),
    'login',
  )
  if (response.totpRequired === true) {
    return { totpRequired: true }
  }
  if (isRecord(response.user) && typeof response.user.id === 'number') {
    return { totpRequired: false }
  }
  throw new ApiError('The server returned an invalid login response.', 502)
}

export async function verifyLoginFactor(code: string, isRecoveryCode: boolean): Promise<void> {
  await postJson('/api/auth/login/totp/', isRecoveryCode ? { recoveryCode: code } : { code })
}

export async function signOut(): Promise<void> {
  await postJson('/api/auth/logout/', {})
}

export async function getTelegramLinkStatus(): Promise<TelegramLinkStatus> {
  const payload = requireRecord(
    await requestJson('/api/auth/telegram/link/'),
    'Telegram link status',
  )
  if (
    typeof payload.isConfigured !== 'boolean' ||
    typeof payload.isLinked !== 'boolean' ||
    (payload.linkedAt !== null &&
      (typeof payload.linkedAt !== 'string' || !Number.isFinite(Date.parse(payload.linkedAt))))
  ) {
    throw new ApiError('The server returned invalid Telegram link status.', 502)
  }
  return {
    isConfigured: payload.isConfigured,
    isLinked: payload.isLinked,
    linkedAt: payload.linkedAt,
  }
}

export async function createTelegramLink(): Promise<TelegramLink> {
  const payload = requireRecord(await postJson('/api/auth/telegram/link/', {}), 'Telegram link')
  if (
    typeof payload.linkUrl !== 'string' ||
    typeof payload.expiresAt !== 'string' ||
    !Number.isFinite(Date.parse(payload.expiresAt))
  ) {
    throw new ApiError('The server returned invalid Telegram link data.', 502)
  }
  let linkUrl: URL
  try {
    linkUrl = new URL(payload.linkUrl)
  } catch (error) {
    if (!(error instanceof TypeError)) {
      throw error
    }
    throw new ApiError('The server returned an invalid Telegram link.', 502)
  }
  if (
    linkUrl.protocol !== 'https:' ||
    linkUrl.hostname !== 't.me' ||
    !linkUrl.searchParams.has('start')
  ) {
    throw new ApiError('The server returned an invalid Telegram link.', 502)
  }
  return { linkUrl: linkUrl.toString(), expiresAt: payload.expiresAt }
}

export async function unlinkTelegramAccount(): Promise<void> {
  const csrfToken = await getCsrfToken()
  await requestJson('/api/auth/telegram/link/', {
    method: 'DELETE',
    headers: { 'X-CSRFToken': csrfToken },
  })
}

export async function getUserManagementData(): Promise<UserManagementData> {
  const payload = requireRecord(await requestJson('/api/auth/users/'), 'user management')
  if (
    !Array.isArray(payload.users) ||
    !Array.isArray(payload.roles) ||
    !Array.isArray(payload.sites)
  ) {
    throw new ApiError('The server returned invalid user management data.', 502)
  }
  const roles = payload.roles.map((value) => {
    const role = requireRecord(value, 'role')
    if (typeof role.value !== 'string' || typeof role.label !== 'string') {
      throw new ApiError('The server returned invalid role data.', 502)
    }
    return { value: role.value, label: role.label }
  })
  return {
    users: payload.users.map(parseManagedUser),
    roles,
    sites: payload.sites.map(parseSite),
  }
}

export async function saveUser(input: UserInput, userId?: number): Promise<ManagedUser> {
  const csrfToken = await getCsrfToken()
  const response = await requestJson(userId ? `/api/auth/users/${userId}/` : '/api/auth/users/', {
    method: userId ? 'PATCH' : 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': csrfToken,
    },
    body: JSON.stringify(input),
  })
  return parseManagedUser(response)
}

export async function getDeviceManagementData(): Promise<DeviceManagementData> {
  const payload = requireRecord(await requestJson('/api/devices/'), 'device management')
  if (!Array.isArray(payload.devices) || !Array.isArray(payload.sites)) {
    throw new ApiError('The server returned invalid device management data.', 502)
  }
  return {
    devices: payload.devices.map(parseDevice),
    sites: payload.sites.map(parseSite),
  }
}

export async function getDeviceOverview(deviceId: number): Promise<DeviceOverview> {
  const payload = requireRecord(
    await requestJson(`/api/devices/${deviceId}/overview/`),
    'device overview',
  )
  if (!Array.isArray(payload.interfaces)) {
    throw new ApiError('The server returned invalid device overview data.', 502)
  }
  return {
    device: parseDevice(payload.device),
    interfaces: payload.interfaces.map(parseInterface),
  }
}

export async function getDeviceHistory(
  deviceId: number,
  range: HistoryRange,
  interfaceId?: number,
): Promise<DeviceHistory> {
  const query = new URLSearchParams({ range })
  if (interfaceId !== undefined) {
    query.set('interfaceId', String(interfaceId))
  }
  return parseHistory(await requestJson(`/api/devices/${deviceId}/history/?${query.toString()}`))
}

export async function saveDevice(input: DeviceInput, deviceId?: number): Promise<DeviceRecord> {
  const csrfToken = await getCsrfToken()
  const response = await requestJson(deviceId ? `/api/devices/${deviceId}/` : '/api/devices/', {
    method: deviceId ? 'PATCH' : 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': csrfToken,
    },
    body: JSON.stringify(input),
  })
  return parseDevice(response)
}

export async function deactivateDevice(deviceId: number): Promise<void> {
  const csrfToken = await getCsrfToken()
  await requestJson(`/api/devices/${deviceId}/`, {
    method: 'DELETE',
    headers: { 'X-CSRFToken': csrfToken },
  })
}
