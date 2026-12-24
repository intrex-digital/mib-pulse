import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { type DeviceRecord, getDeviceManagementData, saveDevice } from '../../services/api'
import { DevicesScreen } from './DevicesScreen'

vi.mock('../../services/api', () => ({
  ApiError: class ApiError extends Error {},
  getDeviceManagementData: vi.fn(),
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

beforeEach(() => {
  vi.mocked(getDeviceManagementData).mockResolvedValue({
    devices: [device],
    sites: [site],
  })
  vi.mocked(saveDevice).mockReset()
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

  it('shows inventory without add or edit controls to read-only device viewers', async () => {
    render(<DevicesScreen canManageDevices={false} />)

    expect(await screen.findByRole('heading', { name: 'Core Router' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add device' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit Core Router' })).not.toBeInTheDocument()
    expect(screen.getByText('Community configured')).toBeInTheDocument()
  })
})
