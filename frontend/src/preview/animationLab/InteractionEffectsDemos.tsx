import { motion, useMotionValue, useSpring } from 'motion/react'
import { useState } from 'react'

function VelocityTiltCard({ disabled }: { disabled: boolean }) {
  const rx = useMotionValue(0)
  const ry = useMotionValue(0)
  const srx = useSpring(rx, { stiffness: 220, damping: 24 })
  const sry = useSpring(ry, { stiffness: 220, damping: 24 })

  return (
    <motion.div
      className="alab-box"
      style={{
        rotateX: disabled ? 0 : srx,
        rotateY: disabled ? 0 : sry,
        transformPerspective: 700,
      }}
      onMouseMove={(e) => {
        if (disabled) return
        const rect = e.currentTarget.getBoundingClientRect()
        const px = (e.clientX - rect.left) / rect.width - 0.5
        const py = (e.clientY - rect.top) / rect.height - 0.5
        rx.set(-py * 7)
        ry.set(px * 7)
      }}
      onMouseLeave={() => {
        rx.set(0)
        ry.set(0)
      }}
    >
      <p className="alab-box-label">Velocity Tilt (Preview Only)</p>
      <p className="alab-box-meta" style={{ marginBottom: 0 }}>
        Subtle, bounded spring perspective tilt on pointer hover. Disabled on touch and reduced
        motion.
      </p>
    </motion.div>
  )
}

function CursorSpotlightBox({ disabled }: { disabled: boolean }) {
  const [pos, setPos] = useState({ x: 0, y: 0, active: false })
  return (
    <div
      className="alab-spotlight-card"
      onMouseMove={(e) => {
        if (disabled) return
        const rect = e.currentTarget.getBoundingClientRect()
        setPos({ x: e.clientX - rect.left, y: e.clientY - rect.top, active: true })
      }}
      onMouseLeave={() => setPos((p) => ({ ...p, active: false }))}
    >
      <div
        className="alab-spotlight-layer"
        style={{
          opacity: pos.active && !disabled ? 1 : 0,
          background: `radial-gradient(220px circle at ${pos.x}px ${pos.y}px, rgba(17,17,17,0.08), transparent 75%)`,
        }}
      />
      <p className="alab-box-label">Cursor Spotlight (Preview Only)</p>
      <p className="alab-box-meta" style={{ marginBottom: 0 }}>
        Monochrome radial pointer highlight on Pure White (#FFFFFF) surface.
      </p>
    </div>
  )
}

export function InteractionEffectsDemos({ reducedMotion }: { reducedMotion: boolean }) {
  const [textKey, setTextKey] = useState(0)
  const words = 'Human oversight remains mandatory for every civic resolution.'.split(' ')
  const chars = 'Your Concern. Our Responsibility.'.split('')

  return (
    <>
      <section id="sec-effects" className="alab-section" aria-labelledby="h-effects">
        <div className="alab-section-head">
          <h2 id="h-effects" className="alab-section-title">
            E. Interaction Effects &amp; Scroll Reveal
          </h2>
          <span className="alab-source-tag">
            Velocity Tilt · Cursor Spotlight · BlurFade · SplitText · TextGenerate · whileInView
          </span>
        </div>

        <div className="alab-grid-3" style={{ marginBottom: '1.25rem' }}>
          <VelocityTiltCard disabled={reducedMotion} />
          <CursorSpotlightBox disabled={reducedMotion} />
          <div className="alab-box" key={`text-${textKey}`}>
            <p className="alab-box-label">BlurFade / SplitText / TextGenerate</p>
            <motion.p
              initial={reducedMotion ? false : { opacity: 0, filter: 'blur(4px)' }}
              animate={{ opacity: 1, filter: 'blur(0px)' }}
              transition={{ duration: 0.35 }}
              style={{ margin: '0.2rem 0 0.45rem', fontWeight: 600, fontSize: '0.94rem' }}
            >
              {chars.map((ch, idx) => (
                <motion.span
                  key={`${idx}-${ch}`}
                  initial={reducedMotion ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: reducedMotion ? 0 : idx * 0.014, duration: 0.18 }}
                  style={{ display: 'inline-block', whiteSpace: ch === ' ' ? 'pre' : 'normal' }}
                >
                  {ch}
                </motion.span>
              ))}
            </motion.p>
            <p style={{ margin: '0 0 0.65rem', fontSize: '0.82rem', color: '#525252' }}>
              {words.map((w, idx) => (
                <motion.span
                  key={`${idx}-${w}`}
                  initial={reducedMotion ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: reducedMotion ? 0 : idx * 0.05, duration: 0.22 }}
                  style={{ display: 'inline-block', marginRight: '0.25rem' }}
                >
                  {w}
                </motion.span>
              ))}
            </p>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => setTextKey((k) => k + 1)}
            >
              Replay Text Effects
            </button>
          </div>
        </div>

        <div className="alab-scroll-stage">
          <div className="alab-sticky-note">
            <p className="alab-box-label">Once-Only Scroll Reveal</p>
            <p className="alab-box-meta" style={{ marginBottom: 0 }}>
              Cards on the right reveal once via <code>whileInView</code> (
              <code>viewport=&#123;&#123; once: true &#125;&#125;</code>) with no continuous scroll
              loops.
            </p>
          </div>
          <div style={{ display: 'grid', gap: '0.75rem' }}>
            {[
              '01 · Intake Step Reveal (once-only)',
              '02 · Officer Review Reveal (once-only)',
              '03 · Citizen Confirmation Reveal (once-only)',
            ].map((label, idx) => (
              <motion.div
                key={label}
                className="alab-box"
                initial={reducedMotion ? false : { opacity: 0, y: 10 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.25 }}
                transition={{ duration: 0.25, delay: reducedMotion ? 0 : idx * 0.05 }}
              >
                <p className="alab-box-label" style={{ marginBottom: 0 }}>
                  {label}
                </p>
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      <section id="sec-recommended" className="alab-section" aria-labelledby="h-recommended">
        <div className="alab-section-head">
          <h2 id="h-recommended" className="alab-section-title">
            Recommended for HackFusion Production
          </h2>
          <span className="alab-source-tag">Phase 4.15.6 Integration Candidates</span>
        </div>

        <div className="alab-grid-2">
          <div className="alab-box">
            <p className="alab-box-label">Citizen Experience</p>
            <ul className="alab-rec-list">
              <li>Stepper Transition &amp; Animated Form Validation</li>
              <li>Form Draft Save + Draft Saved Tick + Retry Interaction</li>
              <li>Language Switch (मराठी / हिन्दी / English) Fade</li>
              <li>Status Timeline &amp; Resolution Confirm / Reopen Card</li>
            </ul>
          </div>
          <div className="alab-box">
            <p className="alab-box-label">Officer Experience</p>
            <ul className="alab-rec-list">
              <li>Tab Pill Glide (Details / AI / Workflow / Communication)</li>
              <li>Search Expand &amp; Command Palette (Ctrl+K)</li>
              <li>Staggered List Reveal &amp; Origin Aware Action Menu</li>
              <li>Slide-to-Confirm Gate for consequential status/escalation actions</li>
            </ul>
          </div>
          <div className="alab-box">
            <p className="alab-box-label">AI Investigation</p>
            <ul className="alab-rec-list">
              <li>Citation Highlight Bridge (click citation → highlight SOP excerpt)</li>
              <li>Skeleton Handoff for recommendation &amp; workflow loading</li>
              <li>Smooth Accordion for evidence gaps &amp; excerpts</li>
            </ul>
          </div>
          <div className="alab-box">
            <p className="alab-box-label">Shared UI</p>
            <ul className="alab-rec-list">
              <li>Button to Progress &amp; Morphing Copy-ID Pill</li>
              <li>Accessible Toggle Squash &amp; Notification Toasts</li>
              <li>AnimatePresence Confirmation Modal (Escape support) &amp; SLA Chip</li>
            </ul>
          </div>
        </div>
      </section>
    </>
  )
}
