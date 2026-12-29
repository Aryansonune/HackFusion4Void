import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { SlideToConfirmGate } from './ButtonsDemos.tsx'

const SYNTHETIC_EXCERPTS = [
  {
    id: 'WATER-01',
    title: 'SOP WATER-01 — Distribution Valve Inspection',
    excerpt:
      'Synthetic demo SOP: Inspect district distribution valve within 24 hours for multi-household pressure loss reports.',
  },
  {
    id: 'WATER-02',
    title: 'SOP WATER-02 — Citizen Pressure Update',
    excerpt:
      'Synthetic demo SOP: Notify affected ward citizens when scheduled valve maintenance exceeds 6 hours.',
  },
] as const

export function OfficerAIDemos({
  reducedMotion,
  onOpenModal,
}: {
  reducedMotion: boolean
  onOpenModal: () => void
}) {
  const [officerTab, setOfficerTab] = useState<'details' | 'ai' | 'workflow' | 'comm'>('ai')
  const [activeCitation, setActiveCitation] = useState<string | null>(null)
  const [aiSkeleton, setAiSkeleton] = useState(false)
  const [queueKey, setQueueKey] = useState(0)
  const [accordionOpen, setAccordionOpen] = useState(true)
  const [officerMenuOpen, setOfficerMenuOpen] = useState(false)
  const [confirmActionType, setConfirmActionType] = useState<
    'Approve Recommendation' | 'Send Citizen Update' | 'Escalate'
  >('Approve Recommendation')

  function handleCitationClick(id: string) {
    setActiveCitation(id)
    const el = document.getElementById(`sop-excerpt-${id}`)
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'nearest' })
    }
  }

  return (
    <section id="sec-officer-ai" className="alab-section" aria-labelledby="h-officer-ai">
      <div className="alab-section-head">
        <h2 id="h-officer-ai" className="alab-section-title">
          D. Officer &amp; AI Workflow
        </h2>
        <span className="alab-source-tag">
          Citation Bridge · Tab Glide · Slide-to-Confirm · Staggered Queue · Accordion · AI Skeleton
        </span>
      </div>

      <div className="alab-grid-2">
        {/* Citation Highlight Bridge */}
        <div className="alab-box">
          <p className="alab-box-label">Citation Highlight Bridge</p>
          <p className="alab-box-meta">
            Click a synthetic AI citation to scroll to and highlight its matching SOP excerpt.
          </p>
          <div className="alab-btn-row" style={{ marginBottom: '0.85rem' }}>
            {SYNTHETIC_EXCERPTS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`alab-btn ${activeCitation === item.id ? '' : 'secondary'}`}
                onClick={() => handleCitationClick(item.id)}
              >
                Cite [{item.id}]
              </button>
            ))}
            {activeCitation && (
              <button
                type="button"
                className="alab-eye-btn"
                style={{ position: 'static' }}
                onClick={() => setActiveCitation(null)}
              >
                Clear
              </button>
            )}
          </div>

          <div style={{ display: 'grid', gap: '0.6rem' }}>
            {SYNTHETIC_EXCERPTS.map((item) => {
              const highlighted = activeCitation === item.id
              return (
                <motion.div
                  key={item.id}
                  id={`sop-excerpt-${item.id}`}
                  animate={{
                    borderColor: highlighted ? '#111111' : '#e5e5e5',
                    backgroundColor: highlighted ? '#f5f5f5' : '#ffffff',
                  }}
                  transition={reducedMotion ? { duration: 0 } : { duration: 0.2 }}
                  style={{
                    border: '1px solid #e5e5e5',
                    borderRadius: '6px',
                    padding: '0.7rem 0.85rem',
                  }}
                >
                  <strong style={{ fontSize: '0.84rem', display: 'block' }}>{item.title}</strong>
                  <span style={{ fontSize: '0.82rem', color: '#525252' }}>{item.excerpt}</span>
                </motion.div>
              )
            })}
          </div>
        </div>

        {/* Officer Tab Pill Glide + Skeleton + Origin Menu + Modal */}
        <div className="alab-box">
          <p className="alab-box-label">
            Officer Workspace Tabs, AI Skeleton Handoff &amp; Action Menu
          </p>
          <p className="alab-box-meta">
            Case-review tab switching with AI loading skeleton and confirmation modal.
          </p>
          <div className="alab-tabs" role="tablist" aria-label="Officer case tabs" style={{ marginBottom: '0.85rem' }}>
            {(
              [
                { id: 'details', label: 'Details' },
                { id: 'ai', label: 'AI Investigation' },
                { id: 'workflow', label: 'Workflow' },
                { id: 'comm', label: 'Communication' },
              ] as const
            ).map((t) => {
              const selected = officerTab === t.id
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className="alab-tab-btn"
                  onClick={() => setOfficerTab(t.id)}
                >
                  {selected && (
                    <motion.span
                      layoutId="alab-officer-tab-pill"
                      className="alab-tab-indicator"
                      transition={
                        reducedMotion
                          ? { duration: 0 }
                          : { type: 'spring', stiffness: 380, damping: 32 }
                      }
                    />
                  )}
                  <span className="alab-tab-label">{t.label}</span>
                </button>
              )
            })}
          </div>

          <div className="alab-btn-row" style={{ marginBottom: '0.75rem', position: 'relative' }}>
            <button
              type="button"
              className="alab-btn secondary"
              onClick={() => setAiSkeleton((s) => !s)}
            >
              {aiSkeleton ? 'Show AI Result' : 'Toggle AI Skeleton'}
            </button>
            <button type="button" className="alab-btn secondary" onClick={onOpenModal}>
              Open Confirmation Modal
            </button>
            <div style={{ position: 'relative' }}>
              <button
                type="button"
                className="alab-btn secondary"
                onClick={() => setOfficerMenuOpen((o) => !o)}
              >
                Officer Menu ▾
              </button>
              <AnimatePresence>
                {officerMenuOpen && (
                  <motion.div
                    className="alab-menu-popover"
                    style={{ transformOrigin: 'top left' }}
                    initial={reducedMotion ? false : { opacity: 0, scale: 0.94 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={reducedMotion ? undefined : { opacity: 0, scale: 0.94 }}
                    transition={{ duration: 0.14 }}
                  >
                    {['Assign Field Officer', 'Flag Missing Evidence'].map((act) => (
                      <button
                        key={act}
                        type="button"
                        className="alab-menu-item"
                        onClick={() => setOfficerMenuOpen(false)}
                      >
                        {act}
                      </button>
                    ))}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>

          {aiSkeleton ? (
            <div className="alab-skeleton-card" aria-busy="true">
              <div className="alab-skel-line" style={{ width: '45%' }} />
              <div className="alab-skel-line" style={{ width: '88%' }} />
            </div>
          ) : (
            <div className="alab-loaded-card">
              <strong>Advisory ({officerTab.toUpperCase()}):</strong> Ready for officer inspection.
            </div>
          )}
        </div>

        {/* Staggered List Reveal + Smooth Accordion */}
        <div className="alab-box">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <p className="alab-box-label" style={{ margin: 0 }}>
              Staggered Queue Reveal &amp; Evidence Accordion
            </p>
            <button
              type="button"
              className="alab-eye-btn"
              style={{ position: 'static' }}
              onClick={() => setQueueKey((k) => k + 1)}
            >
              Replay List
            </button>
          </div>
          <ul key={queueKey} className="alab-stagger-list">
            {[
              '#HG-2026-041 · Water Supply · BREACHED',
              '#HG-2026-048 · Road Repair · AT_RISK',
              '#HG-2026-052 · Streetlight · ON_TRACK',
            ].map((row, idx) => (
              <motion.li
                key={row}
                initial={reducedMotion ? false : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: reducedMotion ? 0 : idx * 0.06, duration: 0.2 }}
              >
                {row}
              </motion.li>
            ))}
          </ul>

          <div style={{ marginTop: '0.85rem', borderTop: '1px solid #e5e5e5', paddingTop: '0.65rem' }}>
            <button
              type="button"
              className="alab-accordion-btn"
              aria-expanded={accordionOpen}
              onClick={() => setAccordionOpen((o) => !o)}
            >
              <span>Evidence &amp; Grievance Details Accordion</span>
              <span>{accordionOpen ? '−' : '+'}</span>
            </button>
            <AnimatePresence initial={false}>
              {accordionOpen && (
                <motion.div
                  initial={reducedMotion ? false : { opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: 'auto' }}
                  exit={reducedMotion ? undefined : { opacity: 0, height: 0 }}
                  transition={{ duration: 0.18 }}
                  style={{ overflow: 'hidden' }}
                >
                  <p style={{ margin: '0.45rem 0 0', fontSize: '0.84rem', color: '#525252' }}>
                    Confirmed backend snapshot: Department D002 · Submitted 2026-12-25 · Missing
                    field pressure reading.
                  </p>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>

        {/* Officer Slide-to-Confirm Gate */}
        <div className="alab-box">
          <p className="alab-box-label">Officer Consequential Action Gate</p>
          <p className="alab-box-meta">
            Human approval slider for Approve Recommendation / Send Citizen Update / Escalate.
          </p>
          <div className="alab-btn-row" style={{ marginBottom: '0.75rem' }}>
            {(
              ['Approve Recommendation', 'Send Citizen Update', 'Escalate'] as const
            ).map((opt) => (
              <button
                key={opt}
                type="button"
                className={`alab-eye-btn ${confirmActionType === opt ? 'active' : ''}`}
                style={{
                  position: 'static',
                  background: confirmActionType === opt ? '#111111' : '#ffffff',
                  color: confirmActionType === opt ? '#ffffff' : '#111111',
                }}
                onClick={() => setConfirmActionType(opt)}
              >
                {opt}
              </button>
            ))}
          </div>
          <SlideToConfirmGate
            key={confirmActionType}
            label={`Slide to ${confirmActionType}`}
            confirmedText={`${confirmActionType} confirmed (preview)`}
            reducedMotion={reducedMotion}
          />
        </div>
      </div>
    </section>
  )
}
