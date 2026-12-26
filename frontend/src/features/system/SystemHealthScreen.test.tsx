import { fireEvent, render, screen } from '@testing-library/react'
import { StrictMode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getSystemHealth } from '../../services/api'
import { SystemHealthScreen } from './SystemHealthScreen'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return { ...actual, getSystemHealth: vi.fn() }
})

beforeEach(() => {
  vi.mocked(getSystemHealth).mockResolvedValue({
    checkedAt: '2026-01-01T00:00:00Z',
    overallStatus: 'degraded',
    services: [
      {
        name: 'poller',
        label: 'SNMP poller',
        status: 'healthy',
        lastSeenAt: '2026-01-01T00:00:00Z',
      },
      {
        name: 'metric-writer',
        label: 'Metric writer',
        status: 'unhealthy',
        lastSeenAt: null,
      },
      {
        name: 'telegram-bot',
        label: 'Telegram bot',
        status: 'disabled',
        lastSeenAt: null,
      },
    ],
  })
})

describe('SystemHealthScreen', () => {
  it('shows per-service heartbeat state and supports manual refresh', async () => {
    render(
      <StrictMode>
        <SystemHealthScreen />
      </StrictMode>,
    )

    expect(await screen.findByText('Healthy')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'SNMP poller' })).toBeInTheDocument()
    expect(screen.getByText('Metric writer')).toBeInTheDocument()
    expect(screen.getByText('Unhealthy')).toBeInTheDocument()
    expect(screen.getByText('Not configured')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Refresh system health' }))
    expect(getSystemHealth).toHaveBeenCalledTimes(3)
  })
})
