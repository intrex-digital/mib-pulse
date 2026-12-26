import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createTelegramLink,
  getTelegramLinkStatus,
  unlinkTelegramAccount,
} from '../../services/api'
import { TelegramAccountLink } from './TelegramAccountLink'

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>()
  return {
    ...actual,
    createTelegramLink: vi.fn(),
    getTelegramLinkStatus: vi.fn(),
    unlinkTelegramAccount: vi.fn(),
  }
})

beforeEach(() => {
  vi.mocked(getTelegramLinkStatus).mockResolvedValue({
    isConfigured: true,
    isLinked: false,
    linkedAt: null,
  })
  vi.mocked(createTelegramLink).mockResolvedValue({
    linkUrl: 'https://t.me/mibpulse_test_bot?start=one-time-token',
    expiresAt: '2026-01-01T00:15:00Z',
  })
  vi.mocked(unlinkTelegramAccount).mockResolvedValue()
})

describe('TelegramAccountLink', () => {
  it('creates an expiring private-chat link and lets the user refresh status', async () => {
    render(<TelegramAccountLink />)
    fireEvent.click(await screen.findByRole('button', { name: 'Link Telegram' }))

    const link = await screen.findByRole('link', { name: 'Open Telegram to connect' })
    expect(link).toHaveAttribute('href', 'https://t.me/mibpulse_test_bot?start=one-time-token')
    expect(screen.getByText(/one-time link expires/)).toBeInTheDocument()
    expect(createTelegramLink).toHaveBeenCalledOnce()

    vi.mocked(getTelegramLinkStatus).mockResolvedValueOnce({
      isConfigured: true,
      isLinked: true,
      linkedAt: '2026-01-01T00:00:00Z',
    })
    fireEvent.click(screen.getByRole('button', { name: 'Check connection' }))

    expect(await screen.findByText('Connected to your Telegram account.')).toBeInTheDocument()
  })

  it('requires confirmation before disconnecting a linked Telegram account', async () => {
    vi.mocked(getTelegramLinkStatus)
      .mockResolvedValueOnce({
        isConfigured: true,
        isLinked: true,
        linkedAt: '2026-01-01T00:00:00Z',
      })
      .mockResolvedValueOnce({
        isConfigured: true,
        isLinked: false,
        linkedAt: null,
      })
    render(<TelegramAccountLink />)
    fireEvent.click(await screen.findByRole('button', { name: 'Disconnect Telegram' }))

    expect(screen.getByText('Disconnecting stops Telegram alerts for this account.')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm disconnect' }))

    await waitFor(() => expect(unlinkTelegramAccount).toHaveBeenCalledOnce())
    expect(await screen.findByRole('button', { name: 'Link Telegram' })).toBeInTheDocument()
  })

  it('explains when the bot is not configured', async () => {
    vi.mocked(getTelegramLinkStatus).mockResolvedValue({
      isConfigured: false,
      isLinked: false,
      linkedAt: null,
    })
    render(<TelegramAccountLink />)

    expect(
      await screen.findByText(
        'Telegram is not configured. Ask an administrator to set up the bot.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Link Telegram' })).not.toBeInTheDocument()
  })
})
