import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  acknowledgeAlert,
  createTelegramLink,
  getAlertHistory,
  getAlerts,
  getDashboardSummary,
  getDeviceHistory,
  getDeviceManagementData,
  getDeviceOverview,
  getSessionUser,
  getSystemHealth,
  getTelegramLinkStatus,
  getUserManagementData,
  saveDevice,
  saveUser,
  signOut,
  unlinkTelegramAccount,
} from '../services/api'
import App from './App'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    acknowledgeAlert: vi.fn(),
    getDashboardSummary: vi.fn(),
    getAlertHistory: vi.fn(),
    getAlerts: vi.fn(),
    getDeviceHistory: vi.fn(),
    getDeviceManagementData: vi.fn(),
    getDeviceOverview: vi.fn(),
    getSessionUser: vi.fn(),
    getSystemHealth: vi.fn(),
    getTelegramLinkStatus: vi.fn(),
    getUserManagementData: vi.fn(),
    saveDevice: vi.fn(),
    saveUser: vi.fn(),
    signOut: vi.fn(),
    createTelegramLink: vi.fn(),
    unlinkTelegramAccount: vi.fn(),
  }
})

const sessionUser = {
  id: 1,
  username: 'admin',
  email: 'admin@example.test',
  firstName: 'System',
  lastName: 'Admin',
  role: 'super_admin',
  roleLabel: 'Super Admin',
  canManageUsers: true,
  canManageSystem: true,
  canViewDevices: true,
  canManageDevices: true,
  canViewAlerts: true,
  canManageAlerts: true,
}

beforeEach(() => {
  window.localStorage.clear()
  window.location.hash = ''
  vi.mocked(getDeviceManagementData).mockClear()
  vi.mocked(getSessionUser).mockResolvedValue(sessionUser)
  vi.mocked(getSystemHealth).mockResolvedValue({
    checkedAt: '2026-01-01T00:00:00Z',
    overallStatus: 'healthy',
    services: [],
  })
  vi.mocked(getTelegramLinkStatus).mockResolvedValue({
    isConfigured: false,
    isLinked: false,
    linkedAt: null,
  })
  vi.mocked(createTelegramLink).mockResolvedValue({
    linkUrl: 'https://t.me/mibpulse_test_bot?start=test-token',
    expiresAt: '2026-01-01T00:15:00Z',
  })
  vi.mocked(unlinkTelegramAccount).mockResolvedValue()
  vi.mocked(getDeviceManagementData).mockResolvedValue({ devices: [], sites: [] })
  vi.mocked(getDeviceOverview).mockReset()
  vi.mocked(getDeviceHistory).mockReset()
  vi.mocked(getAlerts).mockResolvedValue([])
  vi.mocked(getDashboardSummary).mockResolvedValue({
    updatedAt: '2026-01-01T00:00:00Z',
    devices: { total: 0, online: 0, offline: 0, unknown: 0 },
    alerts: { open: 0, acknowledged: 0, recent: [] },
  })
  vi.mocked(getAlertHistory).mockResolvedValue([])
  vi.mocked(acknowledgeAlert).mockReset()
  vi.mocked(getUserManagementData).mockResolvedValue({
    users: [],
    roles: [{ value: 'read_only_viewer', label: 'Read-Only Viewer' }],
    sites: [],
  })
  vi.mocked(saveDevice).mockReset()
  vi.mocked(saveUser).mockReset()
  vi.mocked(signOut).mockResolvedValue()
})

describe('App', () => {
  it('renders the application shell and live dashboard', async () => {
    render(<App />)

    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(screen.getByText('MibPulse')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main menu' })).toBeInTheDocument()
    expect(await screen.findByText('Active devices')).toBeInTheDocument()
    expect(
      screen.getByText(
        'No active devices are being monitored yet. Add devices to start collecting network health.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('searchbox', { name: 'Global search' })).toBeDisabled()
    expect(document.documentElement).toHaveAttribute('data-theme', 'light')
  })

  it('navigates between sections and collapses the sidebar', async () => {
    render(<App />)

    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'Devices' }))
    expect(window.location.hash).toBe('#devices')
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Devices' })).toBeInTheDocument()
    })
    expect(screen.getByRole('link', { name: 'Devices' })).toHaveAttribute('aria-current', 'page')

    fireEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
  })

  it('toggles and persists the theme preference', async () => {
    const { unmount } = render(<App />)

    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark mode' }))
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
    expect(window.localStorage.getItem('mibpulse.theme')).toBe('dark')

    unmount()
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
    expect(screen.getByRole('button', { name: 'Switch to light mode' })).toBeInTheDocument()
  })

  it('opens the mobile navigation and closes it after choosing a section', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    const openButton = screen.getByRole('button', { name: 'Open navigation' })
    fireEvent.click(openButton)

    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    fireEvent.click(screen.getByRole('link', { name: 'Map' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Map' })).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Open navigation' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })

  it('shows user management only to users with the capability', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'Users' }))

    expect(await screen.findByRole('heading', { name: 'No users yet' })).toBeInTheDocument()
  })

  it('opens system health for users with the system capability', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'System health' }))

    expect(await screen.findByRole('heading', { name: 'System health' })).toBeInTheDocument()
    expect(getSystemHealth).toHaveBeenCalledOnce()
  })

  it('hides system health from users without the system capability', async () => {
    vi.mocked(getSessionUser).mockResolvedValueOnce({
      ...sessionUser,
      canManageSystem: false,
    })
    render(<App />)

    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(screen.queryByRole('link', { name: 'System health' })).not.toBeInTheDocument()
  })

  it('opens the device inventory for users with device-view access', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'Devices' }))

    expect(await screen.findByRole('heading', { name: 'No devices yet' })).toBeInTheDocument()
    expect(getDeviceManagementData).toHaveBeenCalledOnce()
  })

  it('opens the alert acknowledgement view for alert viewers', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'Alerts' }))

    expect(await screen.findByRole('heading', { name: 'No open alerts' })).toBeInTheDocument()
    expect(getAlerts).toHaveBeenCalledWith('open')
  })

  it('keeps deep-linked interface pages inside the Devices section', async () => {
    const device = {
      id: 10,
      name: 'Core Router',
      site: { id: 1, name: 'North', isActive: true },
      managementAddress: '192.0.2.10',
      snmpVersion: 'v2c' as const,
      snmpPort: 161,
      snmpUsername: '',
      snmpAuthProtocol: '',
      snmpPrivacyProtocol: '',
      description: '',
      isActive: true,
      hasSnmpCommunity: true,
      hasSnmpAuthKey: false,
      hasSnmpPrivacyKey: false,
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    }
    vi.mocked(getDeviceManagementData).mockResolvedValue({
      devices: [device],
      sites: [device.site],
    })
    vi.mocked(getDeviceOverview).mockResolvedValue({
      device,
      interfaces: [
        {
          id: 30,
          ifIndex: 2,
          name: 'eth0',
          description: 'Uplink',
          alias: '',
          ifType: 6,
          speedBps: 1_000_000_000,
          macAddress: '',
        },
      ],
    })
    vi.mocked(getDeviceHistory).mockResolvedValue({ range: '1h', series: [] })
    window.location.hash = '#devices/10/interfaces/30'
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Devices' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'eth0' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Devices' })).toHaveAttribute('aria-current', 'page')
  })

  it('hides device navigation from users without device-view access', async () => {
    vi.mocked(getSessionUser).mockResolvedValueOnce({
      ...sessionUser,
      role: 'read_only_viewer',
      roleLabel: 'Read-Only Viewer',
      canManageUsers: false,
      canManageSystem: false,
      canViewDevices: false,
      canManageDevices: false,
      canViewAlerts: false,
      canManageAlerts: false,
    })
    render(<App />)

    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(screen.queryByRole('link', { name: 'Devices' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Alerts' })).not.toBeInTheDocument()
  })

  it('creates a user from the user management form', async () => {
    vi.mocked(saveUser).mockResolvedValue({
      id: 2,
      username: 'operator',
      email: '',
      firstName: '',
      lastName: '',
      role: 'read_only_viewer',
      roleLabel: 'Read-Only Viewer',
      sites: [],
      isActive: true,
      lastLogin: null,
      dateJoined: '2026-01-01T00:00:00Z',
    })
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByRole('link', { name: 'Users' }))
    await screen.findByRole('heading', { name: 'No users yet' })
    fireEvent.click(screen.getAllByRole('button', { name: 'Add user' })[0])

    fireEvent.change(screen.getByLabelText('Username'), {
      target: { value: 'operator' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'Strong-unique-password-512!' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'Strong-unique-password-512!' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create user' }))

    expect(await screen.findByText('User created.')).toBeInTheDocument()
    expect(saveUser).toHaveBeenCalledWith(
      expect.objectContaining({
        username: 'operator',
        role: 'read_only_viewer',
        password: 'Strong-unique-password-512!',
        passwordConfirmation: 'Strong-unique-password-512!',
      }),
      undefined,
    )
  })

  it('signs out from the account menu and returns to login', async () => {
    render(<App />)
    await screen.findByRole('heading', { name: 'Dashboard' })
    fireEvent.click(screen.getByLabelText('Account menu, admin'))
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Sign in to MibPulse' })).toBeInTheDocument()
    expect(signOut).toHaveBeenCalledOnce()
  })

  it('shows the login screen when there is no authenticated session', async () => {
    vi.mocked(getSessionUser).mockRejectedValueOnce(new ApiError('Authentication required.', 401))
    render(<App />)

    expect(await screen.findByRole('heading', { name: 'Sign in to MibPulse' })).toBeInTheDocument()
    expect(screen.getByLabelText('Username or email')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Main menu' })).not.toBeInTheDocument()
  })
})
