import {
  Activity,
  Bell,
  ChevronDown,
  Gauge,
  HeartPulse,
  type LucideIcon,
  Map as MapIcon,
  Menu,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Router,
  Search,
  UserRound,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { EmptyState, ErrorState, LoadingState } from '../components/FeedbackStates'
import { ThemeProvider } from '../components/ThemeProvider'
import { ThemeToggle } from '../components/ThemeToggle'
import { TelegramAccountLink } from '../features/account/TelegramAccountLink'
import { AlertsScreen } from '../features/alerts/AlertsScreen'
import { LoginScreen } from '../features/auth/LoginScreen'
import { DashboardScreen } from '../features/dashboard/DashboardScreen'
import { DevicesScreen } from '../features/devices/DevicesScreen'
import { SystemHealthScreen } from '../features/system/SystemHealthScreen'
import { UserManagementScreen } from '../features/users/UserManagementScreen'
import { ApiError, getSessionUser, type SessionUser, signOut } from '../services/api'

interface Section {
  id: string
  label: string
  description: string
  Icon: LucideIcon
}

const sections: Section[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    description: 'Network health and active alerts at a glance.',
    Icon: Gauge,
  },
  {
    id: 'map',
    label: 'Map',
    description: 'Explore network sites and links.',
    Icon: MapIcon,
  },
  {
    id: 'devices',
    label: 'Devices',
    description: 'View and manage monitored network devices.',
    Icon: Router,
  },
  {
    id: 'alerts',
    label: 'Alerts',
    description: 'Review and acknowledge open alerts.',
    Icon: Bell,
  },
  {
    id: 'ipam',
    label: 'IPAM',
    description: 'Plan and track IP address allocations.',
    Icon: Network,
  },
]
const dashboardSection = sections[0]
const usersSection: Section = {
  id: 'users',
  label: 'Users',
  description: 'Manage user accounts, roles, and site access.',
  Icon: UserRound,
}
const systemSection: Section = {
  id: 'system',
  label: 'System health',
  description: 'Monitor MibPulse services and dependencies.',
  Icon: HeartPulse,
}

function getAvailableSections(user: SessionUser): Section[] {
  const availableSections = sections.filter((section) => {
    if (section.id === 'devices') {
      return user.canViewDevices
    }
    if (section.id === 'alerts') {
      return user.canViewAlerts
    }
    return true
  })
  if (user.canManageUsers) {
    availableSections.push(usersSection)
  }
  if (user.canManageSystem) {
    availableSections.push(systemSection)
  }
  return availableSections
}

function getActiveSection(user: SessionUser): Section {
  const hash = window.location.hash.slice(1).split('/')[0]
  return getAvailableSections(user).find((section) => section.id === hash) ?? dashboardSection
}

function AppShell({ user, onSignedOut }: { user: SessionUser; onSignedOut: () => void }) {
  const [activeSection, setActiveSection] = useState(() => getActiveSection(user))
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState<string | null>(null)
  const availableSections = getAvailableSections(user)
  const displayName = `${user.firstName} ${user.lastName}`.trim() || user.username
  const avatarLabel = displayName.slice(0, 1).toLocaleUpperCase()

  const navigateToSection = (section: Section) => {
    const hash = `#${section.id}`
    if (window.location.hash !== hash) {
      window.location.hash = hash
    }
    setActiveSection(section)
    setMobileNavigationOpen(false)
  }

  useEffect(() => {
    const updateSection = () => setActiveSection(getActiveSection(user))
    window.addEventListener('hashchange', updateSection)
    return () => window.removeEventListener('hashchange', updateSection)
  }, [user])

  const handleSignOut = async () => {
    setSigningOut(true)
    setSignOutError(null)
    try {
      await signOut()
      onSignedOut()
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onSignedOut()
        return
      }
      setSignOutError(error instanceof Error ? error.message : 'Could not sign out. Try again.')
    } finally {
      setSigningOut(false)
    }
  }

  useEffect(() => {
    if (!mobileNavigationOpen) {
      return
    }

    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileNavigationOpen(false)
      }
    }

    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [mobileNavigationOpen])

  const sectionHasContent = activeSection.id === 'dashboard'

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <header className="topbar">
        <button
          aria-controls="primary-navigation"
          aria-expanded={mobileNavigationOpen}
          aria-label={mobileNavigationOpen ? 'Close navigation' : 'Open navigation'}
          className="icon-button mobile-navigation-toggle"
          onClick={() => setMobileNavigationOpen((open) => !open)}
          type="button"
        >
          {mobileNavigationOpen ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
        </button>

        <button className="brand" onClick={() => navigateToSection(dashboardSection)} type="button">
          <span aria-hidden="true" className="brand-mark">
            <Activity />
          </span>
          <span className="brand-copy">
            <strong>MibPulse</strong>
            <span>Network monitoring</span>
          </span>
        </button>

        <div className="global-search">
          <Search aria-hidden="true" size={18} />
          <label className="sr-only" htmlFor="global-search">
            Global search
          </label>
          <input
            aria-describedby="search-unavailable"
            disabled
            id="global-search"
            placeholder="Search devices, IPs, MACs..."
            title="Available when monitoring data is connected."
            type="search"
          />
        </div>
        <span className="sr-only" id="search-unavailable">
          Search will be available when monitoring data is connected.
        </span>

        <div className="topbar-actions">
          <div
            aria-label="Active alert count unavailable"
            className="alert-count"
            role="status"
            title="Alert data is not connected yet."
          >
            <Bell aria-hidden="true" size={18} />
            <span aria-hidden="true">—</span>
          </div>
          <ThemeToggle />
          <details className="account-menu">
            <summary aria-label={`Account menu, ${user.username}`}>
              <span aria-hidden="true" className="account-avatar">
                <span>{avatarLabel}</span>
              </span>
              <span className="account-label">{displayName}</span>
              <ChevronDown aria-hidden="true" className="account-chevron" size={16} />
            </summary>
            <div className="account-popover">
              <strong>{displayName}</strong>
              <p>{user.roleLabel}</p>
              <TelegramAccountLink />
              {signOutError && (
                <p className="account-error" role="alert">
                  {signOutError}
                </p>
              )}
              <button
                className="button-secondary account-sign-out"
                disabled={signingOut}
                onClick={() => void handleSignOut()}
                type="button"
              >
                {signingOut ? 'Signing out…' : 'Sign out'}
              </button>
            </div>
          </details>
        </div>
      </header>

      <div className="app-frame">
        {mobileNavigationOpen && (
          <button
            aria-label="Dismiss navigation overlay"
            className="mobile-navigation-backdrop"
            onClick={() => setMobileNavigationOpen(false)}
            type="button"
          />
        )}
        <aside
          aria-label="Primary navigation"
          className="sidebar"
          data-collapsed={sidebarCollapsed}
          data-open={mobileNavigationOpen}
          id="primary-navigation"
        >
          <div className="sidebar-heading">
            <span className="sidebar-section-label">Workspace</span>
            <button
              aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className="icon-button sidebar-collapse-toggle"
              onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
              title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              type="button"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen aria-hidden="true" size={18} />
              ) : (
                <PanelLeftClose aria-hidden="true" size={18} />
              )}
            </button>
          </div>
          <nav aria-label="Main menu" className="sidebar-navigation">
            {availableSections.map((section) => {
              const { id, label, Icon } = section
              return (
                <a
                  aria-current={activeSection.id === id ? 'page' : undefined}
                  aria-label={label}
                  className="sidebar-link"
                  href={`#${id}`}
                  key={id}
                  onClick={() => navigateToSection(section)}
                  title={sidebarCollapsed ? label : undefined}
                >
                  <Icon aria-hidden="true" size={19} strokeWidth={1.8} />
                  <span className="sidebar-link-label">{label}</span>
                </a>
              )
            })}
          </nav>
          <div className="sidebar-footer">
            <span aria-hidden="true" className="connection-indicator" />
            <span className="sidebar-link-label">Monitoring not connected</span>
          </div>
        </aside>

        <main className="main-content" id="main-content">
          <div className="page-heading">
            <div>
              <p className="eyebrow">Network operations</p>
              <h1>{activeSection.label}</h1>
              <p className="page-description">{activeSection.description}</p>
            </div>
          </div>

          {sectionHasContent ? (
            <div className="dashboard-content">
              <DashboardScreen
                canViewAlerts={user.canViewAlerts}
                canViewDevices={user.canViewDevices}
              />
            </div>
          ) : activeSection.id === 'devices' && user.canViewDevices ? (
            <div className="dashboard-content">
              <DevicesScreen canManageDevices={user.canManageDevices} />
            </div>
          ) : activeSection.id === 'alerts' && user.canViewAlerts ? (
            <div className="dashboard-content">
              <AlertsScreen canManageAlerts={user.canManageAlerts} />
            </div>
          ) : activeSection.id === 'users' && user.canManageUsers ? (
            <div className="dashboard-content">
              <UserManagementScreen currentUserId={user.id} />
            </div>
          ) : activeSection.id === 'system' && user.canManageSystem ? (
            <div className="dashboard-content">
              <SystemHealthScreen />
            </div>
          ) : (
            <EmptyState
              description={`${activeSection.label} data and controls will appear here as the related features are built.`}
              title={`${activeSection.label} is not available yet`}
            />
          )}
        </main>
      </div>
    </div>
  )
}

function App() {
  return (
    <ThemeProvider>
      <AuthenticatedApp />
    </ThemeProvider>
  )
}

function AuthenticatedApp() {
  const [user, setUser] = useState<SessionUser | null>(null)
  const [checkingSession, setCheckingSession] = useState(true)
  const [sessionError, setSessionError] = useState<string | null>(null)

  const loadSession = useCallback(async () => {
    setCheckingSession(true)
    setSessionError(null)
    try {
      setUser(await getSessionUser())
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setUser(null)
      } else {
        setSessionError(error instanceof Error ? error.message : 'Could not verify your session.')
      }
    } finally {
      setCheckingSession(false)
    }
  }, [])

  useEffect(() => {
    void loadSession()
  }, [loadSession])

  if (checkingSession) {
    return <LoadingState label="Checking your session" />
  }
  if (sessionError !== null) {
    return (
      <ErrorState
        message={sessionError}
        onRetry={() => void loadSession()}
        title="Could not connect"
      />
    )
  }
  if (user === null) {
    return <LoginScreen onAuthenticated={setUser} />
  }
  return <AppShell onSignedOut={() => setUser(null)} user={user} />
}

export default App
