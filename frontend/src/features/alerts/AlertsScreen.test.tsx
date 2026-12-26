import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { type AlertRecord, acknowledgeAlert, getOpenAlerts } from '../../services/api'
import { AlertsScreen } from './AlertsScreen'

vi.mock('../../services/api', () => ({
  acknowledgeAlert: vi.fn(),
  getOpenAlerts: vi.fn(),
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

beforeEach(() => {
  vi.mocked(getOpenAlerts).mockResolvedValue([openAlert])
  vi.mocked(acknowledgeAlert).mockResolvedValue({ ...openAlert, state: 'acknowledged' })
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
