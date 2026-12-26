import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  createTelegramLink,
  getTelegramLinkStatus,
  type TelegramLink,
  type TelegramLinkStatus,
  unlinkTelegramAccount,
} from '../../services/api'

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError || error instanceof Error) {
    return error.message
  }
  return fallback
}

function formatExpiry(value: string): string {
  const date = new Date(value)
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

export function TelegramAccountLink() {
  const [status, setStatus] = useState<TelegramLinkStatus | null>(null)
  const [link, setLink] = useState<TelegramLink | null>(null)
  const [loading, setLoading] = useState(true)
  const [working, setWorking] = useState(false)
  const [confirmDisconnect, setConfirmDisconnect] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refreshStatus = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const currentStatus = await getTelegramLinkStatus()
      setStatus(currentStatus)
      if (currentStatus.isLinked) {
        setLink(null)
        setConfirmDisconnect(false)
      }
    } catch (requestError) {
      setError(errorMessage(requestError, 'Could not check your Telegram connection.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refreshStatus()
  }, [refreshStatus])

  const handleCreateLink = async () => {
    setWorking(true)
    setError(null)
    try {
      setLink(await createTelegramLink())
    } catch (requestError) {
      setError(errorMessage(requestError, 'Could not create a Telegram link.'))
    } finally {
      setWorking(false)
    }
  }

  const handleDisconnect = async () => {
    setWorking(true)
    setError(null)
    try {
      await unlinkTelegramAccount()
      setLink(null)
      setConfirmDisconnect(false)
      await refreshStatus()
    } catch (requestError) {
      setError(errorMessage(requestError, 'Could not disconnect Telegram.'))
    } finally {
      setWorking(false)
    }
  }

  return (
    <section aria-labelledby="telegram-link-heading" className="telegram-link-panel">
      <h3 id="telegram-link-heading">Telegram alerts</h3>
      {loading ? (
        <p aria-live="polite">Checking connection…</p>
      ) : status === null ? (
        <p className="telegram-link-error" role="alert">
          {error ?? 'Telegram connection status is unavailable.'}
        </p>
      ) : status.isLinked ? (
        <>
          <p className="telegram-link-status">Connected to your Telegram account.</p>
          {confirmDisconnect ? (
            <div className="telegram-link-confirm">
              <p>Disconnecting stops Telegram alerts for this account.</p>
              <button
                className="button-secondary"
                disabled={working}
                onClick={() => void handleDisconnect()}
                type="button"
              >
                {working ? 'Disconnecting…' : 'Confirm disconnect'}
              </button>
              <button
                className="button-tertiary"
                onClick={() => setConfirmDisconnect(false)}
                type="button"
              >
                Keep connected
              </button>
            </div>
          ) : (
            <button
              className="button-tertiary"
              onClick={() => setConfirmDisconnect(true)}
              type="button"
            >
              Disconnect Telegram
            </button>
          )}
        </>
      ) : !status.isConfigured ? (
        <p>Telegram is not configured. Ask an administrator to set up the bot.</p>
      ) : (
        <>
          <p>Link a private Telegram chat to receive alerts for your account.</p>
          {link && (
            <div className="telegram-link-issued">
              <a href={link.linkUrl} rel="noreferrer" target="_blank">
                Open Telegram to connect
              </a>
              <p>This one-time link expires {formatExpiry(link.expiresAt)}.</p>
              <button
                className="button-tertiary"
                onClick={() => void refreshStatus()}
                type="button"
              >
                Check connection
              </button>
            </div>
          )}
          <button
            className="button-secondary"
            disabled={working}
            onClick={() => void handleCreateLink()}
            type="button"
          >
            {working ? 'Creating link…' : link ? 'Create a new link' : 'Link Telegram'}
          </button>
        </>
      )}
      {error && status !== null && (
        <p className="telegram-link-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
