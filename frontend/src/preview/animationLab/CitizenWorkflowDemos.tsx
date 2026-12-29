import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState, type FormEvent } from 'react'

type SlaState = 'ON_TRACK' | 'AT_RISK' | 'BREACHED'

interface ToastItem {
  id: number
  tone: 'success' | 'error' | 'info'
  message: string
}

const TIMELINE_STAGES = ['Submitted', 'Assigned', 'In Progress', 'Resolved'] as const

export function CitizenWorkflowDemos({ reducedMotion }: { reducedMotion: boolean }) {
  // Multi-step form + draft save + retry
  const [step, setStep] = useState<1 | 2>(1)
  const [subject, setSubject] = useState('')
  const [ward, setWard] = useState('Ward 4')
  const [formError, setFormError] = useState<string | null>(null)
  const [draftSavedTick, setDraftSavedTick] = useState(false)
  const [retryFailedOnce, setRetryFailedOnce] = useState(false)
  const [submitState, setSubmitState] = useState<'idle' | 'error' | 'submitted'>('idle')

  // Skeleton handoff
  const [skeletonLoading, setSkeletonLoading] = useState(true)

  // Resolution Confirm / Reopen Card
  const [resolutionOutcome, setResolutionOutcome] = useState<'pending' | 'confirmed' | 'reopen'>(
    'pending',
  )
  const [reopenReason, setReopenReason] = useState('')

  // Status Timeline & SLA Chip
  const [timelineIdx, setTimelineIdx] = useState(2)
  const [slaState, setSlaState] = useState<SlaState>('AT_RISK')

  // Simulated Voice Pulse (no real mic)
  const [voiceActive, setVoiceActive] = useState(false)

  // Notification Toast
  const [toasts, setToasts] = useState<ToastItem[]>([])

  function pushToast(tone: ToastItem['tone'], message: string) {
    const id = Date.now() + Math.floor(Math.random() * 1000)
    setToasts((prev) => [...prev.slice(-2), { id, tone, message }])
  }

  useEffect(() => {
    if (toasts.length === 0) return
    const timer = window.setTimeout(() => {
      setToasts((prev) => prev.slice(1))
    }, 3200)
    return () => window.clearTimeout(timer)
  }, [toasts])

  function handleSaveDraft() {
    setDraftSavedTick(true)
    pushToast('info', `Synthetic draft saved (${subject || 'Untitled'}).`)
    window.setTimeout(() => setDraftSavedTick(false), 2000)
  }

  function handleStep1Next(e: FormEvent) {
    e.preventDefault()
    if (subject.trim().length < 4) {
      setFormError('Please enter at least 4 characters.')
      return
    }
    setFormError(null)
    setStep(2)
  }

  function handleSimulatedSubmit() {
    if (!retryFailedOnce) {
      setRetryFailedOnce(true)
      setSubmitState('error')
      pushToast('error', 'Simulated network error — your draft input is preserved.')
      return
    }
    setSubmitState('submitted')
    pushToast('success', 'Synthetic grievance submitted after retry.')
  }

  const slaMeta: Record<SlaState, { icon: string; text: string }> = {
    ON_TRACK: { icon: '●', text: 'On Track · 18.5h left' },
    AT_RISK: { icon: '▲', text: 'At Risk · 4.2h left' },
    BREACHED: { icon: '■', text: 'Breached · Overdue 2.0h' },
  }

  return (
    <section id="sec-citizen" className="alab-section" aria-labelledby="h-citizen">
      <div className="alab-section-head">
        <h2 id="h-citizen" className="alab-section-title">
          C. Citizen Grievance Workflow
        </h2>
        <span className="alab-source-tag">
          Stepper · Draft Save · Retry · Skeleton · Resolution Confirm · Timeline · SLA · Voice · Toast
        </span>
      </div>

      <div className="alab-grid-2">
        {/* Stepper + Draft Save + Retry */}
        <div className="alab-box">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem' }}>
            <p className="alab-box-label" style={{ margin: 0 }}>
              Stepper, Draft Save &amp; Retry Interaction
            </p>
            {draftSavedTick && <span className="alab-source-tag">✓ Draft saved</span>}
          </div>
          <p className="alab-box-meta" style={{ marginTop: '0.3rem' }}>
            Preserves synthetic input locally across validation, draft save, and simulated retry.
          </p>

          <AnimatePresence mode="wait">
            {step === 1 ? (
              <motion.form
                key="c-step-1"
                initial={reducedMotion ? false : { opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={reducedMotion ? undefined : { opacity: 0, x: 8 }}
                transition={{ duration: 0.16 }}
                onSubmit={handleStep1Next}
              >
                <div style={{ display: 'grid', gap: '0.6rem' }}>
                  <input
                    type="text"
                    aria-label="Citizen sample subject"
                    className="alab-input-plain"
                    placeholder="Describe civic issue (min 4 chars)"
                    value={subject}
                    onChange={(e) => {
                      setSubject(e.target.value)
                      if (formError) setFormError(null)
                    }}
                  />
                  <select
                    aria-label="Citizen sample ward"
                    className="alab-input-plain"
                    value={ward}
                    onChange={(e) => setWard(e.target.value)}
                  >
                    <option value="Ward 4">Ward 4 — Water Supply</option>
                    <option value="Ward 7">Ward 7 — Streetlights</option>
                  </select>
                </div>
                {formError && (
                  <p className="alab-field-msg error" role="alert">
                    {formError}
                  </p>
                )}
                <div className="alab-btn-row" style={{ marginTop: '0.75rem' }}>
                  <button type="submit" className="alab-btn">
                    Next Step
                  </button>
                  <button type="button" className="alab-btn secondary" onClick={handleSaveDraft}>
                    Save Draft
                  </button>
                </div>
              </motion.form>
            ) : (
              <motion.div
                key="c-step-2"
                initial={reducedMotion ? false : { opacity: 0, x: 8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={reducedMotion ? undefined : { opacity: 0, x: -8 }}
                transition={{ duration: 0.16 }}
              >
                <p style={{ margin: '0 0 0.65rem', fontSize: '0.88rem' }}>
                  Review: <strong>{subject}</strong> ({ward})
                </p>
                {submitState === 'error' && (
                  <p className="alab-field-msg error" role="alert">
                    Network timeout simulated. Input preserved—click Retry Submit.
                  </p>
                )}
                {submitState === 'submitted' && (
                  <p className="alab-field-msg" role="status">
                    ✓ Submitted synthetic grievance cleanly.
                  </p>
                )}
                <div className="alab-btn-row" style={{ marginTop: '0.65rem' }}>
                  <button type="button" className="alab-btn secondary" onClick={() => setStep(1)}>
                    Back
                  </button>
                  {submitState !== 'submitted' ? (
                    <button type="button" className="alab-btn" onClick={handleSimulatedSubmit}>
                      {submitState === 'error' ? 'Retry Submit' : 'Simulate Submit (Fails Once)'}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="alab-btn secondary"
                      onClick={() => {
                        setStep(1)
                        setSubmitState('idle')
                        setRetryFailedOnce(false)
                      }}
                    >
                      Reset Demo
                    </button>
                  )}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* Resolution Confirm / Reopen Card */}
        <div className="alab-box">
          <p className="alab-box-label">Resolution Confirm / Reopen Card</p>
          <p className="alab-box-meta">
            Citizen confirms &ldquo;Haan, solve hua&rdquo; or requests reopening (neutral monochrome
            preview).
          </p>
          {resolutionOutcome === 'pending' && (
            <div className="alab-btn-row">
              <button
                type="button"
                className="alab-btn"
                onClick={() => {
                  setResolutionOutcome('confirmed')
                  pushToast('success', 'Citizen confirmed resolution (preview).')
                }}
              >
                Haan, solve hua
              </button>
              <button
                type="button"
                className="alab-btn secondary"
                onClick={() => setResolutionOutcome('reopen')}
              >
                Request Reopen
              </button>
            </div>
          )}
          {resolutionOutcome === 'confirmed' && (
            <div>
              <p className="alab-field-msg" role="status">
                ✓ Marked as citizen-confirmed in preview (no backend change).
              </p>
              <button
                type="button"
                className="alab-btn secondary"
                style={{ marginTop: '0.5rem' }}
                onClick={() => setResolutionOutcome('pending')}
              >
                Reset
              </button>
            </div>
          )}
          {resolutionOutcome === 'reopen' && (
            <div>
              <input
                type="text"
                aria-label="Reopen reason"
                className="alab-input-plain"
                placeholder="Reason for reopening…"
                value={reopenReason}
                onChange={(e) => setReopenReason(e.target.value)}
              />
              <div className="alab-btn-row" style={{ marginTop: '0.6rem' }}>
                <button
                  type="button"
                  className="alab-btn"
                  onClick={() => {
                    pushToast('info', `Reopen requested: ${reopenReason || 'No note'} (preview).`)
                    setResolutionOutcome('pending')
                    setReopenReason('')
                  }}
                >
                  Submit Reopen (Preview)
                </button>
                <button
                  type="button"
                  className="alab-btn secondary"
                  onClick={() => setResolutionOutcome('pending')}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Status Timeline & SLA Countdown Chip */}
        <div className="alab-box">
          <p className="alab-box-label">Status Timeline &amp; SLA Countdown Chip</p>
          <p className="alab-box-meta">
            Distinct icons &amp; labels without color-only cues or blinking.
          </p>
          <ol className="alab-timeline" aria-label="Grievance status timeline">
            {TIMELINE_STAGES.map((stage, idx) => {
              const active = idx <= timelineIdx
              return (
                <li key={stage} className={`alab-tl-step ${active ? 'active' : ''}`}>
                  <span className="alab-tl-marker" aria-hidden="true">
                    {active ? '✓' : '○'}
                  </span>
                  <span>{stage}</span>
                </li>
              )
            })}
          </ol>
          <div className="alab-btn-row" style={{ marginTop: '0.75rem' }}>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => setTimelineIdx((i) => (i + 1) % TIMELINE_STAGES.length)}
            >
              Advance Stage
            </button>
            <span className={`alab-sla-chip ${slaState.toLowerCase()}`}>
              <span aria-hidden="true">{slaMeta[slaState].icon}</span> {slaMeta[slaState].text}
            </span>
          </div>
          <div className="alab-btn-row" style={{ marginTop: '0.5rem' }}>
            {(['ON_TRACK', 'AT_RISK', 'BREACHED'] as const).map((s) => (
              <button
                key={s}
                type="button"
                className="alab-eye-btn"
                style={{ position: 'static' }}
                onClick={() => setSlaState(s)}
              >
                {s}
              </button>
            ))}
          </div>
        </div>

        {/* Skeleton Handoff + Voice Pulse + Notification Toast */}
        <div className="alab-box">
          <p className="alab-box-label">Skeleton Handoff, Simulated Voice Pulse &amp; Toasts</p>
          <p className="alab-box-meta">
            Simulated voice UI only (no microphone access); toast notifications below.
          </p>

          <div className="alab-btn-row" style={{ marginBottom: '0.75rem' }}>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => setSkeletonLoading((l) => !l)}
            >
              {skeletonLoading ? 'Show Loaded Card' : 'Show Skeleton'}
            </button>
            <button
              type="button"
              className={`alab-btn ${voiceActive ? '' : 'secondary'}`}
              aria-pressed={voiceActive}
              onClick={() => setVoiceActive((v) => !v)}
            >
              {voiceActive ? 'Stop Voice Sim' : 'Simulate Voice Input'}
            </button>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => pushToast('success', 'Sample notification toast triggered.')}
            >
              Trigger Toast
            </button>
          </div>

          {voiceActive && (
            <div className="alab-voice-bar" aria-live="polite">
              <span className={`alab-voice-bars ${reducedMotion ? 'static' : ''}`} aria-hidden="true">
                <i /><i /><i /><i />
              </span>
              <span>Simulated Marathi/Hindi voice capture preview (no mic active)</span>
            </div>
          )}

          {skeletonLoading ? (
            <div className="alab-skeleton-card" aria-busy="true">
              <div className="alab-skel-line" style={{ width: '55%' }} />
              <div className="alab-skel-line" style={{ width: '90%' }} />
            </div>
          ) : (
            <div className="alab-loaded-card">
              <strong>#HG-2026-041 · Water Supply</strong>
              <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: '#525252' }}>
                Assigned to Water Supply Dept · Latest update posted.
              </p>
            </div>
          )}

          <div className="alab-toast-stack" aria-live="polite">
            <AnimatePresence>
              {toasts.map((t) => (
                <motion.div
                  key={t.id}
                  className="alab-toast"
                  initial={reducedMotion ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reducedMotion ? undefined : { opacity: 0, y: -6 }}
                  transition={{ duration: 0.15 }}
                >
                  <span>[{t.tone.toUpperCase()}] {t.message}</span>
                  <button
                    type="button"
                    className="alab-eye-btn"
                    style={{ position: 'static' }}
                    onClick={() => setToasts((prev) => prev.filter((item) => item.id !== t.id))}
                  >
                    Dismiss
                  </button>
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  )
}
