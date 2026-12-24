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
}

export interface SiteOption {
  id: number
  name: string
  isActive: boolean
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
    typeof user.canManageUsers !== 'boolean'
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
