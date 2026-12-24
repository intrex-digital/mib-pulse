import { Pencil, Plus, Search, UserRound } from 'lucide-react'
import { type FormEvent, useCallback, useEffect, useMemo, useState } from 'react'
import { EmptyState, ErrorState, LoadingState, SuccessState } from '../../components/FeedbackStates'
import {
  ApiError,
  getUserManagementData,
  type ManagedUser,
  type RoleOption,
  type SiteOption,
  saveUser,
  type UserInput,
  type UserManagementData,
} from '../../services/api'

interface UserManagementScreenProps {
  currentUserId: number
}

function displayName(user: ManagedUser): string {
  const name = `${user.firstName} ${user.lastName}`.trim()
  return name || user.username
}

function formatLastLogin(value: string | null): string {
  if (value === null) {
    return 'Never signed in'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Last sign-in unavailable'
    : `Last sign-in ${new Intl.DateTimeFormat(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)}`
}

export function UserManagementScreen({ currentUserId }: UserManagementScreenProps) {
  const [data, setData] = useState<UserManagementData | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [editingUser, setEditingUser] = useState<ManagedUser | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [saving, setSaving] = useState(false)

  const loadData = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setData(await getUserManagementData())
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Could not load user management data.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadData()
  }, [loadData])

  const filteredUsers = useMemo(() => {
    if (data === null) {
      return []
    }
    const query = search.trim().toLocaleLowerCase()
    if (!query) {
      return data.users
    }
    return data.users.filter((user) =>
      [
        user.username,
        user.email,
        user.firstName,
        user.lastName,
        user.roleLabel,
        ...user.sites.map((site) => site.name),
      ]
        .join(' ')
        .toLocaleLowerCase()
        .includes(query),
    )
  }, [data, search])

  const openCreateForm = () => {
    setEditingUser(null)
    setMutationError(null)
    setFormOpen(true)
  }

  const openEditForm = (user: ManagedUser) => {
    setEditingUser(user)
    setMutationError(null)
    setFormOpen(true)
  }

  const handleSave = async (input: UserInput) => {
    setSaving(true)
    setMutationError(null)
    setSuccessMessage(null)
    try {
      const savedUser = await saveUser(input, editingUser?.id)
      setData((current) => {
        if (current === null) {
          return current
        }
        const users = editingUser
          ? current.users.map((user) => (user.id === savedUser.id ? savedUser : user))
          : [...current.users, savedUser].sort((a, b) => a.username.localeCompare(b.username))
        return { ...current, users }
      })
      setFormOpen(false)
      setEditingUser(null)
      setSuccessMessage(editingUser ? 'User changes saved.' : 'User created.')
    } catch (error) {
      setMutationError(
        error instanceof ApiError
          ? error.message
          : error instanceof Error
            ? error.message
            : 'Could not save this user.',
      )
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return <LoadingState label="Loading users" />
  }
  if (loadError !== null || data === null) {
    return (
      <ErrorState
        message={loadError ?? 'User management data is unavailable.'}
        onRetry={() => void loadData()}
        title="Could not load users"
      />
    )
  }

  return (
    <div className="user-management">
      <div className="user-management-toolbar">
        <label className="user-search">
          <Search aria-hidden="true" size={17} />
          <span className="sr-only">Filter users</span>
          <input
            onChange={(event) => setSearch(event.currentTarget.value)}
            placeholder="Search users, roles, or sites"
            type="search"
            value={search}
          />
        </label>
        <button className="button-primary user-add-button" onClick={openCreateForm} type="button">
          <Plus aria-hidden="true" size={17} />
          Add user
        </button>
      </div>

      {successMessage && <SuccessState>{successMessage}</SuccessState>}
      {mutationError && (
        <p className="user-form-error" role="alert">
          {mutationError}
        </p>
      )}

      {formOpen && (
        <UserForm
          currentUserId={currentUserId}
          onCancel={() => {
            setFormOpen(false)
            setEditingUser(null)
            setMutationError(null)
          }}
          onSave={handleSave}
          roles={data.roles}
          saving={saving}
          sites={data.sites}
          user={editingUser}
        />
      )}

      {filteredUsers.length === 0 ? (
        <EmptyState
          action={
            data.users.length === 0 ? { label: 'Add user', onClick: openCreateForm } : undefined
          }
          description={
            data.users.length === 0
              ? 'Create an account and assign a role and any required sites.'
              : 'Try a different search term.'
          }
          title={data.users.length === 0 ? 'No users yet' : 'No users match'}
          icon={UserRound}
        />
      ) : (
        <ul aria-label="Users" className="user-card-list">
          {filteredUsers.map((user) => (
            <li className="user-card" key={user.id}>
              <div className="user-card-heading">
                <span aria-hidden="true" className="user-card-avatar">
                  <UserRound size={19} />
                </span>
                <div className="user-card-name">
                  <h2>{displayName(user)}</h2>
                  <p>{user.username}</p>
                </div>
                <span className={`user-status ${user.isActive ? 'is-active' : 'is-inactive'}`}>
                  {user.isActive ? 'Active' : 'Inactive'}
                </span>
              </div>
              <dl className="user-card-details">
                <div>
                  <dt>Email</dt>
                  <dd>{user.email || 'Not set'}</dd>
                </div>
                <div>
                  <dt>Role</dt>
                  <dd>{user.roleLabel}</dd>
                </div>
                <div>
                  <dt>Sites</dt>
                  <dd>
                    {user.sites.length
                      ? user.sites.map((site) => site.name).join(', ')
                      : 'No sites assigned'}
                  </dd>
                </div>
                <div>
                  <dt>Last sign-in</dt>
                  <dd>{formatLastLogin(user.lastLogin)}</dd>
                </div>
              </dl>
              <button
                aria-label={`Edit ${displayName(user)}`}
                className="button-secondary user-edit-button"
                onClick={() => openEditForm(user)}
                type="button"
              >
                <Pencil aria-hidden="true" size={15} />
                Edit
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

interface UserFormProps {
  currentUserId: number
  onCancel: () => void
  onSave: (input: UserInput) => void
  roles: RoleOption[]
  saving: boolean
  sites: SiteOption[]
  user: ManagedUser | null
}

function UserForm({ currentUserId, onCancel, onSave, roles, saving, sites, user }: UserFormProps) {
  const [username, setUsername] = useState(user?.username ?? '')
  const [email, setEmail] = useState(user?.email ?? '')
  const [firstName, setFirstName] = useState(user?.firstName ?? '')
  const [lastName, setLastName] = useState(user?.lastName ?? '')
  const [role, setRole] = useState(
    user?.role ?? roles.find((option) => option.value === 'read_only_viewer')?.value ?? '',
  )
  const [siteIds, setSiteIds] = useState(user?.sites.map((site) => site.id) ?? [])
  const [isActive, setIsActive] = useState(user?.isActive ?? true)
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')

  const toggleSite = (siteId: number) => {
    setSiteIds((selected) =>
      selected.includes(siteId) ? selected.filter((id) => id !== siteId) : [...selected, siteId],
    )
  }

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const input: UserInput = {
      username,
      email,
      firstName,
      lastName,
      role,
      siteIds,
      isActive,
    }
    if (password.length > 0) {
      input.password = password
      input.passwordConfirmation = passwordConfirmation
    }
    void onSave(input)
  }

  return (
    <form className="user-form feedback-card" onSubmit={submit}>
      <div className="user-form-heading">
        <div>
          <p className="eyebrow">Access and identity</p>
          <h2>{user ? 'Edit user' : 'Add user'}</h2>
        </div>
        <button
          aria-label="Cancel user editing"
          className="icon-button"
          onClick={onCancel}
          type="button"
        >
          ×
        </button>
      </div>

      <div className="user-form-grid">
        <label>
          Username
          <input
            autoComplete="username"
            maxLength={150}
            onChange={(event) => setUsername(event.currentTarget.value)}
            required
            value={username}
          />
        </label>
        <label>
          Email
          <input
            autoComplete="email"
            onChange={(event) => setEmail(event.currentTarget.value)}
            type="email"
            value={email}
          />
        </label>
        <label>
          First name
          <input
            autoComplete="given-name"
            maxLength={150}
            onChange={(event) => setFirstName(event.currentTarget.value)}
            value={firstName}
          />
        </label>
        <label>
          Last name
          <input
            autoComplete="family-name"
            maxLength={150}
            onChange={(event) => setLastName(event.currentTarget.value)}
            value={lastName}
          />
        </label>
        <label>
          Role
          <select onChange={(event) => setRole(event.currentTarget.value)} required value={role}>
            {roles.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="user-active-toggle">
          <input
            checked={isActive}
            disabled={user?.id === currentUserId}
            onChange={(event) => setIsActive(event.currentTarget.checked)}
            type="checkbox"
          />
          Account active
          {user?.id === currentUserId && (
            <span className="field-help">You cannot deactivate your own account.</span>
          )}
        </label>
      </div>

      <fieldset className="site-assignment">
        <legend>Assigned sites</legend>
        <p>Users can access only the active sites assigned to them.</p>
        {sites.length === 0 ? (
          <p className="field-help">There are no active sites to assign.</p>
        ) : (
          <div className="site-checkbox-list">
            {sites.map((site) => (
              <label key={site.id}>
                <input
                  checked={siteIds.includes(site.id)}
                  onChange={() => toggleSite(site.id)}
                  type="checkbox"
                />
                {site.name}
              </label>
            ))}
          </div>
        )}
      </fieldset>

      <fieldset className="password-fields">
        <legend>{user ? 'Set a new password (optional)' : 'Initial password'}</legend>
        <p>
          {user
            ? 'Leave both fields empty to keep the current password.'
            : 'Choose a password that meets the account security requirements.'}
        </p>
        <div className="user-form-grid">
          <label>
            {user ? 'New password' : 'Password'}
            <input
              autoComplete="new-password"
              onChange={(event) => setPassword(event.currentTarget.value)}
              required={!user}
              type="password"
              value={password}
            />
          </label>
          <label>
            Confirm password
            <input
              autoComplete="new-password"
              onChange={(event) => setPasswordConfirmation(event.currentTarget.value)}
              required={!user || password.length > 0}
              type="password"
              value={passwordConfirmation}
            />
          </label>
        </div>
      </fieldset>

      <div className="user-form-actions">
        <button className="button-secondary" onClick={onCancel} type="button">
          Cancel
        </button>
        <button className="button-primary" disabled={saving} type="submit">
          {saving ? 'Saving…' : user ? 'Save changes' : 'Create user'}
        </button>
      </div>
    </form>
  )
}
