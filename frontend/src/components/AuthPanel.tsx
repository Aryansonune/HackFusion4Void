import { useState, type FormEvent } from 'react'
import { ApiClientError, loginCitizen, registerCitizen } from '../api/intakeClient.ts'
import type { AuthTokenResponse } from '../types/intake.ts'

interface AuthPanelProps {
  onAuthenticated: (session: AuthTokenResponse) => void
}

export function AuthPanel({ onAuthenticated }: AuthPanelProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      if (mode === 'register') {
        await registerCitizen(email.trim(), fullName.trim(), password)
        const session = await loginCitizen(email.trim(), password)
        setNotice('Citizen account created and signed in.')
        onAuthenticated(session)
      } else {
        const session = await loginCitizen(email.trim(), password)
        onAuthenticated(session)
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.message)
      } else {
        setError('Unable to reach authentication service.')
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card auth-card" aria-labelledby="auth-heading">
      <div className="auth-header">
        <h2 id="auth-heading">Citizen Sign In</h2>
        <p className="muted">
          Authenticate with your citizen account before creating conversational drafts or submitting grievances.
        </p>
      </div>

      <div className="tab-row" role="tablist" aria-label="Authentication mode">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'login'}
          className={mode === 'login' ? 'tab active' : 'tab'}
          onClick={() => {
            setMode('login')
            setError(null)
          }}
        >
          Sign In
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'register'}
          className={mode === 'register' ? 'tab active' : 'tab'}
          onClick={() => {
            setMode('register')
            setError(null)
          }}
        >
          Register Citizen
        </button>
      </div>

      {error && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="alert info" role="status">
          {notice}
        </div>
      )}

      <form className="stack" onSubmit={handleSubmit}>
        <label className="field">
          <span>Email Address</span>
          <input
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="citizen@example.org"
          />
        </label>

        {mode === 'register' && (
          <label className="field">
            <span>Full Name</span>
            <input
              type="text"
              required
              minLength={2}
              maxLength={255}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Asha Kulkarni"
            />
          </label>
        )}

        <label className="field">
          <span>Password</span>
          <input
            type="password"
            required
            minLength={8}
            maxLength={128}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Minimum 8 characters"
          />
        </label>

        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? 'Authenticating...' : mode === 'login' ? 'Sign In' : 'Create Account & Sign In'}
        </button>
      </form>
    </section>
  )
}
