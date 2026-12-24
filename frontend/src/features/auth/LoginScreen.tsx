import { Activity, ArrowLeft, KeyRound, ShieldCheck } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { ThemeToggle } from '../../components/ThemeToggle'
import { getSessionUser, type SessionUser, signIn, verifyLoginFactor } from '../../services/api'

interface LoginScreenProps {
  onAuthenticated: (user: SessionUser) => void
}

export function LoginScreen({ onAuthenticated }: LoginScreenProps) {
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [factor, setFactor] = useState('')
  const [totpChallenge, setTotpChallenge] = useState(false)
  const [factorVerified, setFactorVerified] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const finishSignIn = async () => {
    setBusy(true)
    setError(null)
    try {
      onAuthenticated(await getSessionUser())
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : 'Could not load your account. Try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (factorVerified) {
        await finishSignIn()
        return
      }

      if (totpChallenge) {
        const code = factor.trim()
        await verifyLoginFactor(code, code.length > 6)
        setFactorVerified(true)
        await finishSignIn()
        return
      }

      const result = await signIn(identifier.trim(), password)
      if (result.totpRequired) {
        setPassword('')
        setTotpChallenge(true)
        return
      }
      await finishSignIn()
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : 'Sign-in failed. Check your details and try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  const returnToPassword = () => {
    setFactor('')
    setFactorVerified(false)
    setTotpChallenge(false)
    setError(null)
  }

  return (
    <div className="login-page">
      <header className="login-header">
        <div className="login-brand">
          <span aria-hidden="true" className="brand-mark">
            <Activity />
          </span>
          <strong>MibPulse</strong>
        </div>
        <ThemeToggle />
      </header>

      <main className="login-main">
        <section aria-labelledby="login-title" className="login-card">
          <span aria-hidden="true" className="login-icon">
            {totpChallenge ? <ShieldCheck size={23} /> : <KeyRound size={23} />}
          </span>
          <p className="eyebrow">Network operations</p>
          <h1 id="login-title">
            {factorVerified
              ? 'Sign-in verified'
              : totpChallenge
                ? 'Verify it’s you'
                : 'Sign in to MibPulse'}
          </h1>
          <p className="login-description">
            {factorVerified
              ? 'Your account is verified. Continue to load your workspace.'
              : totpChallenge
                ? 'Enter an authenticator code or one of your recovery codes.'
                : 'Use your MibPulse account to continue.'}
          </p>

          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}

          {factorVerified ? (
            <button
              className="button-primary login-submit"
              disabled={busy}
              onClick={() => void finishSignIn()}
              type="button"
            >
              {busy ? 'Loading account…' : 'Continue'}
            </button>
          ) : (
            <form className="login-form" onSubmit={(event) => void submit(event)}>
              {totpChallenge ? (
                <label>
                  Authenticator or recovery code
                  <input
                    autoComplete="one-time-code"
                    onChange={(event) => setFactor(event.currentTarget.value)}
                    required
                    value={factor}
                  />
                </label>
              ) : (
                <>
                  <label>
                    Username or email
                    <input
                      autoComplete="username"
                      onChange={(event) => setIdentifier(event.currentTarget.value)}
                      required
                      value={identifier}
                    />
                  </label>
                  <label>
                    Password
                    <input
                      autoComplete="current-password"
                      onChange={(event) => setPassword(event.currentTarget.value)}
                      required
                      type="password"
                      value={password}
                    />
                  </label>
                </>
              )}
              <button className="button-primary login-submit" disabled={busy} type="submit">
                {busy ? 'Please wait…' : totpChallenge ? 'Verify and sign in' : 'Sign in'}
              </button>
            </form>
          )}

          {totpChallenge && (
            <button className="login-back-button" onClick={returnToPassword} type="button">
              <ArrowLeft aria-hidden="true" size={16} />
              Back to sign in
            </button>
          )}
        </section>
      </main>
      <footer className="login-footer">MibPulse · Secure network operations</footer>
    </div>
  )
}
