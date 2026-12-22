import { useState } from 'react'
import './App.css'
import { AuthPanel } from './components/AuthPanel.tsx'
import { IntakeWorkspace } from './components/IntakeWorkspace.tsx'
import type { AuthTokenResponse } from './types/intake.ts'

export function App() {
  const [session, setSession] = useState<AuthTokenResponse | null>(null)

  return (
    <main className="app-shell">
      {!session ? (
        <div className="auth-shell">
          <div className="intro-header">
            <h1>Agentic Civic Grievance Portal</h1>
            <p className="muted">
              Phase 4.2 Multilingual & Voice Conversational Intake backed by Phase 3 Citizen Governance
            </p>
          </div>
          <AuthPanel onAuthenticated={(nextSession) => setSession(nextSession)} />
        </div>
      ) : (
        <IntakeWorkspace
          token={session.access_token}
          userEmail={session.user.email}
          onSignOut={() => setSession(null)}
        />
      )}
    </main>
  )
}

export default App
