import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '../../components/ThemeProvider'
import { getSessionUser, type SessionUser, signIn, verifyLoginFactor } from '../../services/api'
import { LoginScreen } from './LoginScreen'

vi.mock('../../services/api', () => ({
  getSessionUser: vi.fn(),
  signIn: vi.fn(),
  verifyLoginFactor: vi.fn(),
}))

const user: SessionUser = {
  id: 5,
  username: 'network-admin',
  email: 'admin@example.test',
  firstName: 'Network',
  lastName: 'Admin',
  role: 'super_admin',
  roleLabel: 'Super Admin',
  canManageUsers: true,
  canManageSystem: true,
  canViewDevices: true,
  canManageDevices: true,
  canViewAlerts: true,
  canManageAlerts: true,
}

beforeEach(() => {
  vi.mocked(getSessionUser).mockResolvedValue(user)
  vi.mocked(signIn).mockResolvedValue({ totpRequired: true })
  vi.mocked(verifyLoginFactor).mockResolvedValue()
})

describe('LoginScreen', () => {
  it('completes password and TOTP authentication before opening the session', async () => {
    const onAuthenticated = vi.fn()
    render(
      <ThemeProvider>
        <LoginScreen onAuthenticated={onAuthenticated} />
      </ThemeProvider>,
    )

    fireEvent.change(screen.getByLabelText('Username or email'), {
      target: { value: 'network-admin' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'correct horse battery staple' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Verify it’s you' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Authenticator or recovery code'), {
      target: { value: '123456' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Verify and sign in' }))

    expect(await screen.findByRole('button', { name: 'Continue' })).toBeInTheDocument()
    expect(signIn).toHaveBeenCalledWith('network-admin', 'correct horse battery staple')
    expect(verifyLoginFactor).toHaveBeenCalledWith('123456', false)
    expect(getSessionUser).toHaveBeenCalledOnce()
    expect(onAuthenticated).toHaveBeenCalledWith(user)
  })

  it('recognizes recovery codes as the second factor', async () => {
    render(
      <ThemeProvider>
        <LoginScreen onAuthenticated={vi.fn()} />
      </ThemeProvider>,
    )
    fireEvent.change(screen.getByLabelText('Username or email'), {
      target: { value: 'network-admin' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    fireEvent.change(await screen.findByLabelText('Authenticator or recovery code'), {
      target: { value: 'abcd-efgh-ijkl' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Verify and sign in' }))

    expect(verifyLoginFactor).toHaveBeenCalledWith('abcd-efgh-ijkl', true)
  })

  it('opens the session directly when TOTP is not enabled', async () => {
    vi.mocked(signIn).mockResolvedValue({ totpRequired: false })
    const onAuthenticated = vi.fn()
    render(
      <ThemeProvider>
        <LoginScreen onAuthenticated={onAuthenticated} />
      </ThemeProvider>,
    )
    fireEvent.change(screen.getByLabelText('Username or email'), {
      target: { value: 'network-admin' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'password' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => {
      expect(getSessionUser).toHaveBeenCalledOnce()
      expect(onAuthenticated).toHaveBeenCalledWith(user)
    })
  })
})
