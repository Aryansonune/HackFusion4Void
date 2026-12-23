import { useState } from 'react'
import './App.css'
import { AuthPanel } from './components/AuthPanel.tsx'
import { IntakeWorkspace } from './components/IntakeWorkspace.tsx'
import { OperationsWorkspace } from './components/OperationsWorkspace.tsx'
import type { AuthTokenResponse } from './types/intake.ts'

export function App() {
  const [session, setSession] = useState<AuthTokenResponse | null>(null)

  if (!session) {
    return (
      <main className="app-shell">
        <div className="auth-shell">
          <div className="intro-header">
            <h1>Agentic Civic Grievance Portal</h1>
            <p className="muted">
              Phase 4.2 Multilingual &amp; Voice Conversational Intake and Phase 4.6 Operational Governance
            </p>
          </div>
          <AuthPanel onAuthenticated={(nextSession) => setSession(nextSession)} />
        </div>
      </main>
    )
  }

  const role = session.user.role
  return (
    <main className="app-shell">
      {role === 'CITIZEN' ? (
        <IntakeWorkspace
          token={session.access_token}
          userEmail={session.user.email}
          onSignOut={() => setSession(null)}
        />
      ) : role === 'OFFICER' || role === 'ADMIN' ? (
        <OperationsWorkspace
          token={session.access_token}
          userEmail={session.user.email}
          role={role}
          onSignOut={() => setSession(null)}
        />
      ) : (
        <section className="card auth-shell" role="alert">
          <h2>Unsupported Role</h2>
          <p className="muted">
            Your account role cannot access this workspace. Please sign out and contact an
            administrator.
          </p>
          <button
            type="button"
            className="btn secondary"
            style={{ marginTop: '0.75rem' }}
            onClick={() => setSession(null)}
          >
            Sign Out
          </button>
        </section>
      )}
    </main>
  )
}

export default App
