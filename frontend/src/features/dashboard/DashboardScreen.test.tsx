import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type DashboardSummary, getDashboardSummary } from '../../services/api'
import { DashboardScreen } from './DashboardScreen'

vi.mock('../../services/api', () => ({
  getDashboardSummary: vi.fn(),
}))

const firstSummary: DashboardSummary = {
  updatedAt: '2026-01-01T00:00:00Z',
  devices: { total: 3, online: 2, offline: 1, unknown: 0 },
  alerts: {
    open: 1,
    acknowledged: 1,
    recent: [
      {
        id: 10,
        title: 'Uplink down',
        siteName: 'North',
        deviceName: 'Core Router',
        interfaceName: 'eth0',
        severity: 'critical',
        state: 'open',
        triggeredAt: '2026-01-01T00:00:00Z',
      },
    ],
  },
}

beforeEach(() => {
  vi.mocked(getDashboardSummary).mockReset()
  vi.mocked(getDashboardSummary).mockResolvedValue(firstSummary)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('DashboardScreen', () => {
  it('shows site summary and recent active alerts', async () => {
    render(<DashboardScreen canViewAlerts canViewDevices />)

    expect(await screen.findByText('Active devices')).toBeInTheDocument()
    expect(screen.getByText('Uplink down')).toBeInTheDocument()
    expect(screen.getByText('North · Core Router · eth0')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View alerts' })).toHaveAttribute('href', '#alerts')
  })

  it('refreshes visible dashboard data every 30 seconds', async () => {
    vi.useFakeTimers()
    vi.mocked(getDashboardSummary)
      .mockResolvedValueOnce(firstSummary)
      .mockResolvedValueOnce({
        ...firstSummary,
        updatedAt: '2026-01-01T00:00:30Z',
        devices: { total: 3, online: 1, offline: 2, unknown: 0 },
      })
    render(<DashboardScreen canViewAlerts canViewDevices />)
    await act(async () => {
      await Promise.resolve()
    })
    expect(screen.getByText('Online').nextElementSibling).toHaveTextContent('2')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000)
    })

    expect(getDashboardSummary).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Online').nextElementSibling).toHaveTextContent('1')
  })

  it('refreshes immediately when the dashboard tab becomes visible', async () => {
    vi.mocked(getDashboardSummary)
      .mockResolvedValueOnce(firstSummary)
      .mockResolvedValueOnce({
        ...firstSummary,
        devices: { total: 3, online: 1, offline: 2, unknown: 0 },
      })
    render(<DashboardScreen canViewAlerts canViewDevices />)
    await screen.findByText('Uplink down')

    const visibilityDescriptor = Object.getOwnPropertyDescriptor(document, 'visibilityState')
    try {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
      fireEvent(document, new Event('visibilitychange'))
      expect(getDashboardSummary).toHaveBeenCalledTimes(1)

      Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
      fireEvent(document, new Event('visibilitychange'))
      await waitFor(() => {
        expect(screen.getByText('Online').nextElementSibling).toHaveTextContent('1')
      })
      expect(getDashboardSummary).toHaveBeenCalledTimes(2)
    } finally {
      if (visibilityDescriptor) {
        Object.defineProperty(document, 'visibilityState', visibilityDescriptor)
      } else {
        Reflect.deleteProperty(document, 'visibilityState')
      }
    }
  })

  it('keeps the last successful summary visible after a refresh error', async () => {
    vi.mocked(getDashboardSummary)
      .mockResolvedValueOnce(firstSummary)
      .mockRejectedValueOnce(new Error('Server unavailable.'))
    render(<DashboardScreen canViewAlerts canViewDevices />)

    await screen.findByText('Uplink down')
    screen.getByRole('button', { name: 'Refresh dashboard' }).click()

    expect(await screen.findByText('Connection lost')).toBeInTheDocument()
    expect(screen.getByText('Uplink down')).toBeInTheDocument()
    expect(screen.getByText('2', { selector: 'strong' })).toBeInTheDocument()
  })
})
