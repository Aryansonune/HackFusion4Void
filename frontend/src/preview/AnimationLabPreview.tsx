import { AnimatePresence, MotionConfig, motion, useReducedMotion } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import './animationLab.css'
import { ButtonsDemos } from './animationLab/ButtonsDemos.tsx'
import { CitizenWorkflowDemos } from './animationLab/CitizenWorkflowDemos.tsx'
import { InteractionEffectsDemos } from './animationLab/InteractionEffectsDemos.tsx'
import { NavigationDemos } from './animationLab/NavigationDemos.tsx'
import { OfficerAIDemos } from './animationLab/OfficerAIDemos.tsx'

const PALETTE_COMMANDS = [
  { id: 'sec-nav-search', label: 'Go to A. Navigation & Search' },
  { id: 'sec-buttons', label: 'Go to B. Buttons & Actions' },
  { id: 'sec-citizen', label: 'Go to C. Citizen Grievance Workflow' },
  { id: 'sec-officer-ai', label: 'Go to D. Officer & AI Workflow' },
  { id: 'sec-effects', label: 'Go to E. Interaction Effects' },
  { id: 'sec-recommended', label: 'Go to Recommended for HackFusion Production' },
] as const

export default function AnimationLabPreview() {
  const osReduced = useReducedMotion()
  const [simulateReduced, setSimulateReduced] = useState(false)
  const effectiveReduced = Boolean(osReduced || simulateReduced)

  const [paletteOpen, setPaletteOpen] = useState(false)
  const [paletteQuery, setPaletteQuery] = useState('')
  const [modalOpen, setModalOpen] = useState(false)

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      } else if (e.key === 'Escape') {
        setPaletteOpen(false)
        setModalOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const filteredCommands = useMemo(() => {
    const q = paletteQuery.trim().toLowerCase()
    if (!q) return PALETTE_COMMANDS
    return PALETTE_COMMANDS.filter((c) => c.label.toLowerCase().includes(q))
  }, [paletteQuery])

  function jumpToSection(id: string) {
    setPaletteOpen(false)
    setPaletteQuery('')
    const el = document.getElementById(id)
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: effectiveReduced ? 'auto' : 'smooth', block: 'start' })
    }
  }

  return (
    <MotionConfig reducedMotion={effectiveReduced ? 'always' : 'user'}>
      <div className={`alab-root ${effectiveReduced ? 'alab-reduced-motion' : ''}`}>
        <header className="alab-header">
          <div className="alab-header-inner">
            <div>
              <h1 className="alab-title">HackFusion Animation Lab (Expanded Preview)</h1>
              <p className="alab-subtitle">
                Isolated Pure White (#FFFFFF) + Black (#111111) + Secondary (#525252) civic workflow
                component showcase. Synthetic data only.
              </p>
            </div>
            <div className="alab-controls">
              <button
                type="button"
                className="alab-btn secondary"
                onClick={() => setPaletteOpen(true)}
              >
                Command Palette (Ctrl+K)
              </button>
              <button
                type="button"
                className={`alab-btn ${simulateReduced ? '' : 'secondary'}`}
                aria-pressed={simulateReduced}
                onClick={() => setSimulateReduced((v) => !v)}
              >
                {simulateReduced ? 'Reduced Motion: ON' : 'Simulate Reduced Motion'}
              </button>
              <a href="/" className="alab-btn secondary" style={{ textDecoration: 'none' }}>
                Back to App
              </a>
            </div>
          </div>
        </header>

        <main className="alab-container">
          <nav className="alab-toc" aria-label="Animation Lab sections">
            <a href="#sec-nav-search">A. Navigation &amp; Search</a>
            <a href="#sec-buttons">B. Buttons &amp; Actions</a>
            <a href="#sec-citizen">C. Citizen Workflow</a>
            <a href="#sec-officer-ai">D. Officer &amp; AI</a>
            <a href="#sec-effects">E. Effects &amp; Scroll</a>
            <a href="#sec-recommended">Recommended for Production</a>
          </nav>

          <NavigationDemos
            reducedMotion={effectiveReduced}
            onOpenPalette={() => setPaletteOpen(true)}
          />
          <ButtonsDemos reducedMotion={effectiveReduced} />
          <CitizenWorkflowDemos reducedMotion={effectiveReduced} />
          <OfficerAIDemos
            reducedMotion={effectiveReduced}
            onOpenModal={() => setModalOpen(true)}
          />
          <InteractionEffectsDemos reducedMotion={effectiveReduced} />
        </main>

        {/* Command Palette (Ctrl+K) */}
        <AnimatePresence>
          {paletteOpen && (
            <motion.div
              className="alab-modal-backdrop"
              role="dialog"
              aria-modal="true"
              aria-label="Quick navigation command palette"
              initial={effectiveReduced ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={effectiveReduced ? undefined : { opacity: 0 }}
              transition={{ duration: 0.14 }}
              onClick={() => setPaletteOpen(false)}
            >
              <motion.div
                className="alab-modal-card"
                initial={effectiveReduced ? false : { opacity: 0, scale: 0.97, y: -6 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={effectiveReduced ? undefined : { opacity: 0, scale: 0.97, y: -6 }}
                transition={{ duration: 0.15 }}
                onClick={(e) => e.stopPropagation()}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.65rem' }}>
                  <strong style={{ fontSize: '0.96rem' }}>Command Palette</strong>
                  <button
                    type="button"
                    className="alab-eye-btn"
                    style={{ position: 'static' }}
                    onClick={() => setPaletteOpen(false)}
                  >
                    Esc
                  </button>
                </div>
                <input
                  type="search"
                  aria-label="Filter command palette"
                  className="alab-input-plain"
                  placeholder="Jump to section…"
                  value={paletteQuery}
                  onChange={(e) => setPaletteQuery(e.target.value)}
                  autoFocus
                />
                <ul className="alab-palette-list">
                  {filteredCommands.map((cmd) => (
                    <li key={cmd.id}>
                      <button
                        type="button"
                        className="alab-palette-item"
                        onClick={() => jumpToSection(cmd.id)}
                      >
                        {cmd.label}
                      </button>
                    </li>
                  ))}
                </ul>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Confirmation Modal */}
        <AnimatePresence>
          {modalOpen && (
            <motion.div
              className="alab-modal-backdrop"
              role="dialog"
              aria-modal="true"
              aria-labelledby="alab-modal-title"
              initial={effectiveReduced ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={effectiveReduced ? undefined : { opacity: 0 }}
              transition={{ duration: 0.15 }}
              onClick={() => setModalOpen(false)}
            >
              <motion.div
                className="alab-modal-card"
                initial={effectiveReduced ? false : { opacity: 0, scale: 0.96, y: 8 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={effectiveReduced ? undefined : { opacity: 0, scale: 0.96, y: 8 }}
                transition={{ duration: 0.16 }}
                onClick={(e) => e.stopPropagation()}
              >
                <h3 id="alab-modal-title" style={{ margin: '0 0 0.45rem', fontSize: '1.08rem' }}>
                  Confirm Officer Action (Preview)
                </h3>
                <p style={{ margin: '0 0 1.05rem', color: '#525252', fontSize: '0.88rem' }}>
                  Press Escape or click Close Modal to verify AnimatePresence exit behavior.
                </p>
                <button type="button" className="alab-btn" onClick={() => setModalOpen(false)}>
                  Close Modal
                </button>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </MotionConfig>
  )
}
