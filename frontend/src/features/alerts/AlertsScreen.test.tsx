import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type AlertHistoryEntry,
  type AlertRecord,
  acknowledgeAlert,
  getAlertHistory,
  getAlerts,
} from '../../services/api'
import { AlertsScreen } from './AlertsScreen'

vi.mock('../../services/api', () => ({
  acknowledgeAlert: vi.fn(),
  getAlertHistory: vi.fn(),
  getAlerts: vi.fn(),
}))

const openAlert: AlertRecord = {
  id: 8,
  title: 'Core uplink down',
  message: 'No response from the device.',
  siteName: 'North',
  deviceName: 'Core Router',
  interfaceName: 'uplink0',
  severity: 'critical',
  state: 'open',
  triggeredAt: '2026-12-26T10:00:00Z',
}

const acknowledgedAlert: AlertRecord = {
  ...openAlert,
  id: 9,
  title: 'High CPU',
  state: 'acknowledged',
}

const resolvedAlert: AlertRecord = {
  ...openAlert,
  id: 10,
  title: 'Device recovered',
  state: 'resolved',
}

const alertHistory: AlertHistoryEntry[] = [
  {
    id: 1,
    fromState: '',
    toState: 'open',
    occurredAt: '2026-12-26T10:00:00Z',
    actorUsername: null,
    message: 'Alert opened by device poll.',
  },
  {
    id: 2,
    fromState: 'open',
    toState: 'acknowledged',
    occurredAt: '2026-12-26T10:05:00Z',
    actorUsername: 'noc-operator',
    message: 'Investigating the uplink.',
  },
]

beforeEach(() => {
  vi.mocked(getAlerts).mockImplementation(async (state) => {
    if (state === 'open') {
      return [openAlert]
    }
    if (state === 'acknowledged') {
      return [acknowledgedAlert]
    }
    if (state === 'resolved') {
      return [resolvedAlert]
    }
    return [openAlert, acknowledgedAlert, resolvedAlert]
  })
  vi.mocked(getAlertHistory).mockResolvedValue(alertHistory)
  vi.mocked(acknowledgeAlert).mockResolvedValue({
    ...openAlert,
    state: 'acknowledged',
  })
})

describe('AlertsScreen', () => {
  it('acknowledges an alert and removes it from the open list', async () => {
    render(<AlertsScreen canManageAlerts />)

    expect(await screen.findByRole('heading', { name: 'Core uplink down' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }))

    expect(await screen.findByText('Acknowledged: Core uplink down')).toBeInTheDocument()
    expect(acknowledgeAlert).toHaveBeenCalledWith(openAlert.id)
    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'Core uplink down' })).not.toBeInTheDocument()
    })
  })

  it('keeps an acknowledged alert visible if the filter changes during the request', async () => {
    let resolveAcknowledgement: (alert: AlertRecord) => void = () => {}
    vi.mocked(acknowledgeAlert).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveAcknowledgement = resolve
      }),
    )
    render(<AlertsScreen canManageAlerts />)

    fireEvent.click(await screen.findByRole('button', { name: 'Acknowledge' }))
    fireEvent.click(screen.getByRole('button', { name: 'All' }))
    expect(await screen.findByRole('heading', { name: 'Device recovered' })).toBeInTheDocument()
    resolveAcknowledgement({ ...openAlert, state: 'acknowledged' })

    expect(await screen.findByText('Acknowledged: Core uplink down')).toBeInTheDocument()
    const alertCard = screen.getByRole('heading', { name: 'Core uplink down' }).closest('article')
    expect(alertCard).toHaveTextContent('Acknowledged')
  })

  it('shows alerts by status and provides an all-alerts view', async () => {
    render(<AlertsScreen canManageAlerts />)

    fireEvent.click(await screen.findByRole('button', { name: 'Acknowledged' }))
    expect(await screen.findByRole('heading', { name: 'High CPU' })).toBeInTheDocument()
    expect(getAlerts).toHaveBeenLastCalledWith('acknowledged')

    fireEvent.click(screen.getByRole('button', { name: 'All' }))
    expect(await screen.findByRole('heading', { name: 'Device recovered' })).toBeInTheDocument()
    expect(getAlerts).toHaveBeenLastCalledWith(undefined)
  })

  it('loads and renders alert history for a selected alert', async () => {
    render(<AlertsScreen canManageAlerts />)

    fireEvent.click(await screen.findByRole('button', { name: 'View history' }))

    expect(await screen.findByRole('heading', { name: 'Alert history' })).toBeInTheDocument()
    expect(await screen.findByText('Investigating the uplink.')).toBeInTheDocument()
    expect(screen.getByText('By noc-operator')).toBeInTheDocument()
    expect(getAlertHistory).toHaveBeenCalledWith(openAlert.id)
  })

  it('allows retrying a failed alert history request', async () => {
    vi.mocked(getAlertHistory).mockRejectedValueOnce(new Error('History is unavailable.'))
    render(<AlertsScreen canManageAlerts />)

    fireEvent.click(await screen.findByRole('button', { name: 'View history' }))
    expect(
      await screen.findByRole('heading', { name: 'Could not load alert history' }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await screen.findByText('Investigating the uplink.')).toBeInTheDocument()
    expect(getAlertHistory).toHaveBeenCalledTimes(2)
  })

  it('does not offer acknowledgement to alert viewers without manage access', async () => {
    render(<AlertsScreen canManageAlerts={false} />)

    expect(await screen.findByRole('heading', { name: 'Core uplink down' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument()
  })

  it('keeps an alert visible and reports failed acknowledgements', async () => {
    vi.mocked(acknowledgeAlert).mockRejectedValueOnce(new Error('Permission denied.'))
    render(<AlertsScreen canManageAlerts />)

    fireEvent.click(await screen.findByRole('button', { name: 'Acknowledge' }))

    expect(await screen.findByText('Permission denied.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Core uplink down' })).toBeInTheDocument()
  })
})
