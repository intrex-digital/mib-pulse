import {
  Activity,
  Bell,
  ChevronDown,
  Gauge,
  type LucideIcon,
  Map as MapIcon,
  Menu,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Router,
  Search,
  X,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { EmptyState } from '../components/FeedbackStates'
import { ThemeProvider } from '../components/ThemeProvider'
import { ThemeToggle } from '../components/ThemeToggle'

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
    description: 'Review active incidents and recent alert history.',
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

function getActiveSection(): Section {
  const hash = window.location.hash.slice(1)
  return sections.find((section) => section.id === hash) ?? sections[0]
}

function AppShell() {
  const [activeSection, setActiveSection] = useState(getActiveSection)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false)

  const navigateToSection = (section: Section) => {
    const hash = `#${section.id}`
    if (window.location.hash !== hash) {
      window.location.hash = hash
    }
    setActiveSection(section)
    setMobileNavigationOpen(false)
  }

  useEffect(() => {
    const updateSection = () => setActiveSection(getActiveSection())
    window.addEventListener('hashchange', updateSection)
    return () => window.removeEventListener('hashchange', updateSection)
  }, [])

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
            <summary aria-label="Account menu, signed out">
              <span aria-hidden="true" className="account-avatar">
                <span>?</span>
              </span>
              <span className="account-label">Signed out</span>
              <ChevronDown aria-hidden="true" className="account-chevron" size={16} />
            </summary>
            <div className="account-popover">
              <strong>Not signed in</strong>
              <p>Sign-in and profile controls will be available in the next task.</p>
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
            {sections.map((section) => {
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
              <EmptyState
                description="Add monitored devices and connect polling to see network health, traffic, and alerts here."
                title="No network data yet"
              />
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
      <AppShell />
    </ThemeProvider>
  )
}

export default App
