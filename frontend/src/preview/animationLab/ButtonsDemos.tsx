import { motion, useMotionValue, useSpring } from 'motion/react'
import { useState, type MouseEvent, type ReactNode } from 'react'

export function MagnetButton({
  children,
  disabled = false,
}: {
  children: ReactNode
  disabled?: boolean
}) {
  const x = useMotionValue(0)
  const y = useMotionValue(0)
  const sx = useSpring(x, { stiffness: 260, damping: 20 })
  const sy = useSpring(y, { stiffness: 260, damping: 20 })

  function handleMove(e: MouseEvent<HTMLDivElement>) {
    if (disabled) return
    const rect = e.currentTarget.getBoundingClientRect()
    x.set((e.clientX - (rect.left + rect.width / 2)) * 0.25)
    y.set((e.clientY - (rect.top + rect.height / 2)) * 0.25)
  }

  return (
    <motion.div
      style={{ display: 'inline-block', x: sx, y: sy }}
      onMouseMove={handleMove}
      onMouseLeave={() => {
        x.set(0)
        y.set(0)
      }}
    >
      {children}
    </motion.div>
  )
}

export function SlideToConfirmGate({
  label,
  confirmedText,
  onConfirmed,
  reducedMotion,
}: {
  label: string
  confirmedText: string
  onConfirmed?: () => void
  reducedMotion: boolean
}) {
  const [progress, setProgress] = useState(0)
  const [confirmed, setConfirmed] = useState(false)

  function handleSlide(val: number) {
    setProgress(val)
    if (val >= 95 && !confirmed) {
      setConfirmed(true)
      onConfirmed?.()
    }
  }

  function handleReset() {
    setProgress(0)
    setConfirmed(false)
  }

  return (
    <div className="alab-slide-gate">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', marginBottom: '0.45rem' }}>
        <span style={{ fontSize: '0.84rem', fontWeight: 600 }}>
          {confirmed ? `✓ ${confirmedText}` : label}
        </span>
        {confirmed && (
          <button type="button" className="alab-eye-btn" style={{ position: 'static' }} onClick={handleReset}>
            Reset
          </button>
        )}
      </div>
      <div className="alab-slide-track">
        <motion.div
          className="alab-slide-fill"
          animate={{ width: `${confirmed ? 100 : progress}%` }}
          transition={reducedMotion ? { duration: 0 } : { duration: 0.12 }}
        />
        <input
          type="range"
          min={0}
          max={100}
          value={confirmed ? 100 : progress}
          disabled={confirmed}
          aria-label={label}
          className="alab-slide-range"
          onChange={(e) => handleSlide(Number(e.target.value))}
          onMouseUp={() => {
            if (!confirmed && progress < 95) setProgress(0)
          }}
          onTouchEnd={() => {
            if (!confirmed && progress < 95) setProgress(0)
          }}
        />
      </div>
      <span className="alab-box-meta" style={{ display: 'block', marginTop: '0.35rem', marginBottom: 0 }}>
        Keyboard &amp; pointer accessible: slide to 100% (or press End) to confirm.
      </span>
    </div>
  )
}

export function ButtonsDemos({ reducedMotion }: { reducedMotion: boolean }) {
  const [toggleOn, setToggleOn] = useState(false)
  const [progressState, setProgressState] = useState<'idle' | 'loading' | 'success' | 'error'>('idle')
  const [simulateError, setSimulateError] = useState(false)
  const [copiedId, setCopiedId] = useState(false)

  function runProgressButton() {
    if (progressState === 'loading') return
    setProgressState('loading')
    window.setTimeout(() => {
      setProgressState(simulateError ? 'error' : 'success')
    }, 550)
  }

  function handleCopyId() {
    setCopiedId(true)
    window.setTimeout(() => setCopiedId(false), 1600)
  }

  return (
    <section id="sec-buttons" className="alab-section" aria-labelledby="h-buttons">
      <div className="alab-section-head">
        <h2 id="h-buttons" className="alab-section-title">
          B. Buttons &amp; Actions
        </h2>
        <span className="alab-source-tag">
          Toggle Squash · Magnetic CTA · Button-to-Progress · Copy Pill · Slide-to-Confirm
        </span>
      </div>

      <div className="alab-grid-2">
        <div className="alab-box">
          <p className="alab-box-label">Toggle Squash &amp; Morphing Copy-ID Pill</p>
          <p className="alab-box-meta">
            HackFusion use case: notification opt-in switches and copying `#HG-2026-041`.
          </p>
          <div className="alab-btn-row">
            <button
              type="button"
              role="switch"
              aria-checked={toggleOn}
              className="alab-switch"
              onClick={() => setToggleOn((v) => !v)}
            >
              <motion.span
                className="alab-switch-thumb"
                animate={{ x: toggleOn ? 20 : 0, scaleX: reducedMotion ? 1 : [1, 1.15, 1] }}
                transition={reducedMotion ? { duration: 0 } : { type: 'spring', stiffness: 450, damping: 28 }}
              />
              <span className="alab-switch-text">{toggleOn ? 'Alerts ON' : 'Alerts OFF'}</span>
            </button>

            <motion.button
              type="button"
              className="alab-btn secondary"
              whileTap={reducedMotion ? undefined : { scale: 0.96 }}
              onClick={handleCopyId}
            >
              {copiedId ? '✓ Copied #HG-2026-041' : 'Copy #HG-2026-041'}
            </motion.button>
          </div>
        </div>

        <div className="alab-box">
          <p className="alab-box-label">Button to Progress (Idle → Loading → Success / Error)</p>
          <p className="alab-box-meta">
            HackFusion use case: explicit feedback on intake submission or status mutation.
          </p>
          <div className="alab-btn-row">
            <button type="button" className="alab-btn" onClick={runProgressButton}>
              {progressState === 'idle' && 'Submit Action'}
              {progressState === 'loading' && 'Processing…'}
              {progressState === 'success' && '✓ Completed'}
              {progressState === 'error' && '! Failed — Retry'}
            </button>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => {
                setSimulateError((e) => !e)
                setProgressState('idle')
              }}
            >
              Outcome: {simulateError ? 'Error' : 'Success'}
            </button>
            <button type="button" className="alab-btn secondary" onClick={() => setProgressState('idle')}>
              Reset
            </button>
          </div>
        </div>

        <div className="alab-box">
          <p className="alab-box-label">Get Started Magnetic, Moving Border &amp; Shimmer</p>
          <p className="alab-box-meta">
            HackFusion use case: restrained desktop hero CTA &amp; high-priority action triggers.
          </p>
          <div className="alab-btn-row">
            <MagnetButton disabled={reducedMotion}>
              <button type="button" className="alab-btn">
                Get Started (Magnetic)
              </button>
            </MagnetButton>

            <div className="alab-moving-border-wrap">
              <span className="alab-moving-border-beam" aria-hidden="true" />
              <button type="button" className="alab-moving-border-inner">
                Moving Border
              </button>
            </div>

            <button type="button" className="alab-btn alab-shimmer-btn">
              Monochrome Shimmer
            </button>
          </div>
        </div>

        <div className="alab-box">
          <p className="alab-box-label">Slide-to-Confirm Gate</p>
          <p className="alab-box-meta">
            HackFusion use case: deliberate human confirmation gate for consequential actions.
          </p>
          <SlideToConfirmGate
            label="Slide to confirm grievance submission"
            confirmedText="Human confirmation recorded (preview)"
            reducedMotion={reducedMotion}
          />
        </div>
      </div>
    </section>
  )
}
