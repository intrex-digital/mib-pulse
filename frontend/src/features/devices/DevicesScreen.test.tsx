import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type DeviceHistory,
  type DeviceRecord,
  deactivateDevice,
  getDeviceHistory,
  getDeviceManagementData,
  getDeviceOverview,
  saveDevice,
} from '../../services/api'
import { DevicesScreen } from './DevicesScreen'

vi.mock('../../services/api', () => ({
  ApiError: class ApiError extends Error {},
  deactivateDevice: vi.fn(),
  getDeviceHistory: vi.fn(),
  getDeviceManagementData: vi.fn(),
  getDeviceOverview: vi.fn(),
  saveDevice: vi.fn(),
}))

const site = { id: 1, name: 'North', isActive: true }
const device: DeviceRecord = {
  id: 10,
  name: 'Core Router',
  site,
  managementAddress: '192.0.2.10',
  snmpVersion: 'v2c',
  snmpPort: 161,
  snmpUsername: '',
  snmpAuthProtocol: '',
  snmpPrivacyProtocol: '',
  description: 'Main office gateway',
  isActive: true,
  hasSnmpCommunity: true,
  hasSnmpAuthKey: false,
  hasSnmpPrivacyKey: false,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}
const iface = {
  id: 30,
  ifIndex: 2,
  name: 'eth0',
  description: 'Uplink',
  alias: 'Transit',
  ifType: 6,
  speedBps: 1_000_000_000,
  macAddress: '00:11:22:33:44:55',
}
const deviceHistory: DeviceHistory = {
  range: '1h',
  series: [
    {
      metric: 'cpuUsagePercent',
      label: 'CPU usage',
      unit: '%',
      points: [{ observedAt: '2026-01-01T00:00:00Z', value: 44 }],
    },
  ],
}
const interfaceHistory: DeviceHistory = {
  range: '1h',
  series: [
    {
      metric: 'inboundTraffic',
      label: 'Inbound traffic',
      unit: 'Mbps',
      points: [{ observedAt: '2026-01-01T00:00:00Z', value: 10 }],
    },
    {
      metric: 'ifOperStatus',
      label: 'Interface availability',
      unit: 'state',
      points: [{ observedAt: '2026-01-01T00:00:00Z', value: 1 }],
    },
  ],
}

beforeEach(() => {
  window.location.hash = '#devices'
  vi.mocked(getDeviceManagementData).mockResolvedValue({
    devices: [device],
    sites: [site],
  })
  vi.mocked(getDeviceOverview).mockResolvedValue({
    device,
    interfaces: [iface],
  })
  vi.mocked(getDeviceHistory).mockClear()
  vi.mocked(getDeviceHistory).mockImplementation(async (_id, _range, interfaceId) =>
    interfaceId === undefined ? deviceHistory : interfaceHistory,
  )
  vi.mocked(saveDevice).mockReset()
  vi.mocked(deactivateDevice).mockReset()
})

describe('DevicesScreen', () => {
  it('lists and filters devices by name and site', async () => {
    render(<DevicesScreen canManageDevices />)

    expect(await screen.findByRole('heading', { name: 'Core Router' })).toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Filter devices' }), {
      target: { value: 'south' },
    })

    expect(screen.getByText('No devices match')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Core Router' })).not.toBeInTheDocument()
  })

  it('requires review and explicit confirmation before adding a device', async () => {
    const newDevice = { ...device, id: 11, name: 'Edge Router' }
    vi.mocked(saveDevice).mockResolvedValue(newDevice)
    render(<DevicesScreen canManageDevices />)

    await screen.findByRole('heading', { name: 'Core Router' })
    fireEvent.click(screen.getByRole('button', { name: 'Add device' }))
    fireEvent.change(screen.getByLabelText('Device name'), {
      target: { value: 'Edge Router' },
    })
    fireEvent.change(screen.getByLabelText('Management address'), {
      target: { value: '192.0.2.11' },
    })
    fireEvent.change(screen.getByLabelText('Community string'), {
      target: { value: 'private-community' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Review changes' }))

    const confirmation = await screen.findByRole('alertdialog')
    const reviewButton = screen.getByRole('button', { name: 'Review details' })
    const confirmButton = screen.getByRole('button', { name: 'Confirm and add' })
    expect(confirmation).toHaveAttribute('aria-modal', 'true')
    expect(reviewButton).toHaveFocus()
    expect(saveDevice).not.toHaveBeenCalled()
    fireEvent.keyDown(confirmation, { key: 'Tab', shiftKey: true })
    expect(confirmButton).toHaveFocus()
    fireEvent.keyDown(confirmation, { key: 'Tab' })
    expect(reviewButton).toHaveFocus()
    fireEvent.keyDown(confirmation, { key: 'Escape' })
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    const reviewChangesButton = screen.getByRole('button', { name: 'Review changes' })
    expect(reviewChangesButton).toHaveFocus()
    fireEvent.click(reviewChangesButton)
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm and add' }))

    expect(await screen.findByText('Device added.')).toBeInTheDocument()
    expect(saveDevice).toHaveBeenCalledWith(
      expect.objectContaining({
        siteId: 1,
        name: 'Edge Router',
        managementAddress: '192.0.2.11',
        snmpCommunity: 'private-community',
      }),
      undefined,
    )
  })

  it('keeps existing credentials hidden and unchanged when editing', async () => {
    vi.mocked(saveDevice).mockResolvedValue(device)
    render(<DevicesScreen canManageDevices />)

    await screen.findByRole('heading', { name: 'Core Router' })
    fireEvent.click(screen.getByRole('button', { name: 'Edit Core Router' }))
    expect(screen.getByPlaceholderText('Leave blank to keep the current value')).toHaveValue('')
    fireEvent.change(screen.getByLabelText('Device name'), {
      target: { value: 'Core Router West' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Review changes' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm changes' }))

    expect(await screen.findByText('Device changes saved.')).toBeInTheDocument()
    const payload = vi.mocked(saveDevice).mock.calls[0][0]
    expect(payload.name).toBe('Core Router West')
    expect(payload).not.toHaveProperty('snmpCommunity')
  })

  it('deactivates a device while preserving its inventory record', async () => {
    vi.mocked(deactivateDevice).mockResolvedValue()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<DevicesScreen canManageDevices />)

    await screen.findByRole('heading', { name: 'Core Router' })
    fireEvent.click(screen.getByRole('button', { name: 'Deactivate Core Router' }))

    expect(confirm).toHaveBeenCalledWith(
      'Deactivate Core Router? Polling will stop, but the device and its history will be preserved.',
    )
    expect(await screen.findByText(/Core Router deactivated/)).toBeInTheDocument()
    expect(screen.getByText('Inactive')).toBeInTheDocument()
    expect(deactivateDevice).toHaveBeenCalledWith(device.id)
    expect(screen.queryByRole('button', { name: 'Deactivate Core Router' })).not.toBeInTheDocument()
    confirm.mockRestore()
  })

  it('shows inventory without add or edit controls to read-only device viewers', async () => {
    render(<DevicesScreen canManageDevices={false} />)

    expect(await screen.findByRole('heading', { name: 'Core Router' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add device' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit Core Router' })).not.toBeInTheDocument()
    expect(screen.getByText('Community configured')).toBeInTheDocument()
  })

  it('opens device and interface detail pages with their history charts', async () => {
    render(<DevicesScreen canManageDevices={false} />)

    await screen.findByRole('heading', { name: 'Core Router' })
    fireEvent.click(screen.getByRole('button', { name: 'View Core Router' }))
    expect(await screen.findByRole('heading', { name: 'Device history' })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: 'CPU usage history chart' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Interfaces' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'View interface eth0' }))
    expect(await screen.findByRole('heading', { name: 'eth0' })).toBeInTheDocument()
    expect(
      await screen.findByRole('img', { name: 'Inbound traffic history chart' }),
    ).toBeInTheDocument()
    expect(getDeviceHistory).toHaveBeenCalledWith(10, '1h', 30)
    expect(window.location.hash).toBe('#devices/10/interfaces/30')
  })

  it('refreshes visible device and interface history without hiding current charts', async () => {
    const intervalSpy = vi.spyOn(window, 'setInterval')
    const { unmount } = render(<DevicesScreen canManageDevices={false} />)
    try {
      await screen.findByRole('heading', { name: 'Core Router' })
      fireEvent.click(screen.getByRole('button', { name: 'View Core Router' }))
      await screen.findByRole('img', { name: 'CPU usage history chart' })
      fireEvent.click(screen.getByRole('button', { name: 'View interface eth0' }))
      await screen.findByRole('img', { name: 'Inbound traffic history chart' })

      const refreshCall = intervalSpy.mock.calls.filter(([, delay]) => delay === 30_000).at(-1)
      const refresh = refreshCall?.[0]
      expect(refreshCall).toBeDefined()
      expect(typeof refresh).toBe('function')
      await act(async () => {
        if (typeof refresh === 'function') {
          refresh()
        }
        await Promise.resolve()
      })

      expect(getDeviceHistory).toHaveBeenCalledTimes(4)
      expect(screen.getByRole('img', { name: 'Inbound traffic history chart' })).toBeVisible()
    } finally {
      unmount()
      intervalSpy.mockRestore()
    }
  })

  it('keeps device and interface state unknown when samples are absent', async () => {
    vi.mocked(getDeviceHistory).mockResolvedValue({ range: '1h', series: [] })
    render(<DevicesScreen canManageDevices={false} />)

    await screen.findByRole('heading', { name: 'Core Router' })
    fireEvent.click(screen.getByRole('button', { name: 'View Core Router' }))

    expect(await screen.findByText('No device history yet')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('No status data')
    expect(screen.queryByRole('img', { name: 'Device availability history chart' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'View interface eth0' }))
    expect(await screen.findByText('No interface history yet')).toBeInTheDocument()
    expect(screen.getAllByRole('status').map((status) => status.textContent)).toEqual([
      'No status data',
      'No status data',
    ])
    expect(screen.queryByRole('img', { name: 'Interface availability history chart' })).toBeNull()
  })
})
