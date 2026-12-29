import { useReducedMotion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LanguageSelector } from '../ui/index.ts'
import './authTheme.css'
import './roleSelection.css'

interface RoleSelectionPageProps {
  onSelectCitizenLogin: () => void
  onSelectCitizenRegister: () => void
  onSelectOfficialLogin: () => void
  onNavigateHome: () => void
}

type L = [string, string, string] // English, Hindi, Marathi
type Portal = 'citizen' | 'official'

/* badge.js style spring, stepped at a fixed 60 fps */
function spring(stiffness: number, damping: number) {
  return {
    value: 0,
    target: 0,
    velocity: 0,
    step() {
      this.velocity = (this.velocity + (this.target - this.value) * stiffness) * damping
      this.value += this.velocity
    },
  }
}

const LAST_KEY = 'hf-last-portal'
function readLast(): Portal | null {
  try {
    const v = window.localStorage.getItem(LAST_KEY)
    return v === 'citizen' || v === 'official' ? v : null
  } catch {
    return null
  }
}

const TEXT = {
  back: ['← Back', '← वापस', '← मागे'] as L,
  eyebrow: ['HackFusion 4.0 · Civic Grievance Redressal', 'HackFusion 4.0 · नागरिक शिकायत निवारण', 'HackFusion 4.0 · नागरी तक्रार निवारण'] as L,
  title: ['Choose Your Portal', 'अपना पोर्टल चुनें', 'तुमचे पोर्टल निवडा'] as L,
  lead: ['Citizens report and track problems. Officials review and resolve them. Pick the one that is you.', 'नागरिक समस्या दर्ज और ट्रैक करते हैं। अधिकारी उनकी जाँच और समाधान करते हैं। अपना विकल्प चुनें।', 'नागरिक तक्रार नोंदवतात व पाहतात. अधिकारी तपासून निराकरण करतात. तुमचा पर्याय निवडा.'] as L,
  citizenBadge: ['Public Access', 'सार्वजनिक पहुंच', 'सार्वजनिक प्रवेश'] as L,
  citizenTitle: ['Citizen Portal', 'नागरिक पोर्टल', 'नागरिक पोर्टल'] as L,
  citizenDesc: ['Register grievances, track complaints, and receive live updates.', 'शिकायतें दर्ज करें, ट्रैक करें और लाइव अपडेट पाएँ।', 'तक्रारी नोंदवा, ट्रॅक करा आणि थेट अपडेट्स मिळवा.'] as L,
  citizenBtn: ['Continue as Citizen', 'नागरिक के रूप में आगे बढ़ें', 'नागरिक म्हणून पुढे जा'] as L,
  citizenReg: ['New citizen? Create an account', 'नए नागरिक? खाता बनाएँ', 'नवीन नागरिक? खाते तयार करा'] as L,
  citizenPoints: [
    ['Voice & map-pin reporting', 'बोलकर और मैप पिन से रिपोर्ट', 'आवाज व नकाशा पिनने तक्रार'],
    ['Live SLA due-date tracking', 'लाइव समय-सीमा ट्रैकिंग', 'थेट मुदत ट्रॅकिंग'],
    ['Downloadable case dossier', 'डाउनलोड करने योग्य केस फ़ाइल', 'डाउनलोड करण्यायोग्य केस फाइल'],
  ] as L[],
  officialBadge: ['Authorized Personnel', 'अधिकृत अधिकारी', 'अधिकृत कर्मचारी'] as L,
  officialTitle: ['Official Portal', 'अधिकारी पोर्टल', 'अधिकारी पोर्टल'] as L,
  officialDesc: ['Authorized government personnel can review, process, and resolve grievances.', 'अधिकृत अधिकारी शिकायतों की समीक्षा और समाधान कर सकते हैं।', 'अधिकृत अधिकारी तक्रारींची तपासणी आणि निराकरण करू शकतात.'] as L,
  officialBtn: ['Official Login', 'अधिकारी लॉगिन', 'अधिकारी लॉगिन'] as L,
  officialNote: ['Official accounts are created by your System Administrator.', 'अधिकारी खाते सिस्टम प्रशासक बनाते हैं।', 'अधिकारी खाती सिस्टम प्रशासक तयार करतात.'] as L,
  officialPoints: [
    ['Assigned case queue & filters', 'सौंपे मामलों की सूची', 'सोपवलेल्या प्रकरणांची यादी'],
    ['Resolution verification & notes', 'समाधान सत्यापन और नोट्स', 'निराकरण पडताळणी व नोंदी'],
    ['Status updates citizens can follow', 'नागरिकों के लिए स्थिति अपडेट', 'नागरिकांसाठी स्थिती अद्यतने'],
  ] as L[],
  lastUsed: ['Last used', 'पिछली बार', 'मागच्या वेळी'] as L,
  emergency: ['Life in danger? Call 112 first. Do not file a complaint and wait.', 'जान को ख़तरा? पहले 112 पर कॉल करें। शिकायत दर्ज करके इंतज़ार न करें।', 'जीव धोक्यात? आधी 112 वर कॉल करा. तक्रार नोंदवून थांबू नका.'] as L,
  flippingCitizen: ['Opening Citizen Portal…', 'नागरिक पोर्टल खुल रहा है…', 'नागरिक पोर्टल उघडत आहे…'] as L,
  flippingOfficial: ['Opening Official Portal…', 'अधिकारी पोर्टल खुल रहा है…', 'अधिकारी पोर्टल उघडत आहे…'] as L,
}

/* Snowflakes positioned so they land cleanly across the two portal cards rather than falling to the floor */
const CARD_FLAKES = Array.from({ length: 18 }, (_, i) => ({
  id: i,
  left: `${(i * 5.6 + 2) % 94}%`,
  size: 4 + (i % 3) * 2,
  duration: 3.8 + (i % 5) * 0.9,
  delay: -(i * 0.45),
}))

export function RoleSelectionPage({
  onSelectCitizenLogin,
  onSelectCitizenRegister,
  onSelectOfficialLogin,
  onNavigateHome,
}: RoleSelectionPageProps) {
  const prefersReducedMotion = Boolean(useReducedMotion())
  const { i18n } = useTranslation()
  const code = (i18n?.language ?? 'en').slice(0, 2)
  const li = code === 'hi' ? 1 : code === 'mr' ? 2 : 0
  const s = (x: L) => x[li]

  const [running, setRunning] = useState<Portal | null>(null)
  const [touched, setTouched] = useState(false)
  const [last] = useState(readLast)
  const busy = useRef(false)
  const frame = useRef(0)
  const flippers = useRef<Record<Portal, HTMLDivElement | null>>({ citizen: null, official: null })
  const docks = useRef<Record<Portal, HTMLButtonElement | null>>({ citizen: null, official: null })

  useEffect(() => () => window.cancelAnimationFrame(frame.current), [])

  function start(portal: Portal, done: () => void) {
    if (busy.current) return
    try {
      window.localStorage.setItem(LAST_KEY, portal)
    } catch {
      /* storage blocked */
    }
    const card = flippers.current[portal]
    const button = docks.current[portal]
    if (prefersReducedMotion || !card || !button) {
      done()
      return
    }
    busy.current = true
    setRunning(portal)

    const side = portal === 'citizen' ? 1 : -1
    const angle = 4
    const rad = (angle * Math.PI) / 180
    const from = card.getBoundingClientRect()
    const gap = button.getBoundingClientRect().top - from.bottom
    // How far the lowest corner drops just by tilting; translate covers the rest of the gap.
    const cornerDrop = (from.width / 2) * Math.sin(rad) + (from.height / 2) * (Math.cos(rad) - 1)

    const tilt = spring(0.12, 0.78)
    const x = spring(0.12, 0.78)
    const y = spring(0.12, 0.78)
    const flip = spring(0.008, 0.84)
    tilt.target = angle * side
    x.target = 8 * side
    y.target = gap - cornerDrop

    let phase: 'dip' | 'glow' | 'flip' = 'dip'
    let held = 0
    let previous = 0
    let pending = 0

    function tick(now: number) {
      pending += previous ? Math.min(now - previous, 100) : 1000 / 60
      previous = now
      while (pending >= 1000 / 60) {
        pending -= 1000 / 60
        tilt.step()
        x.step()
        y.step()
        flip.step()
        if (phase === 'dip' && Math.abs(y.target - y.value) < 1 && Math.abs(y.velocity) < 1) {
          phase = 'glow'
          setTouched(true)
        } else if (phase === 'glow' && ++held > 14) {
          phase = 'flip'
          tilt.target = 0
          x.target = 0
          y.target = -16
          flip.target = 1440
        }
      }
      card!.style.transform = `translate3d(${x.value}px, ${y.value}px, 0) rotateZ(${tilt.value}deg) rotateY(${flip.value}deg)`

      if (phase === 'flip' && Math.abs(1440 - flip.value) < 2 && Math.abs(flip.velocity) < 1) {
        done()
        // Reset in case the parent keeps this page mounted
        card!.style.transform = ''
        busy.current = false
        setRunning(null)
        setTouched(false)
        return
      }
      frame.current = window.requestAnimationFrame(tick)
    }
    frame.current = window.requestAnimationFrame(tick)
  }

  const citizenLogin = () => start('citizen', onSelectCitizenLogin)
  const officialLogin = () => start('official', onSelectOfficialLogin)
  const dockClass = (p: Portal) => `rs-dock ${touched && running === p ? 'is-glowing' : ''}`
  const lastTag = (p: Portal) => last === p && <span className="rs-last">{s(TEXT.lastUsed)}</span>

  return (
    <div className="rs-page">
      <div className="rs-top-bar">
        <a
          href="/"
          className="rs-back-link"
          onClick={(e) => {
            e.preventDefault()
            onNavigateHome()
          }}
        >
          {s(TEXT.back)}
        </a>
        <LanguageSelector variant="select" />
      </div>

      <main className="rs-shell" aria-labelledby="role-select-heading">
        <header className="rs-header">
          <p className="rs-eyebrow">{s(TEXT.eyebrow)}</p>
          <h1 id="role-select-heading" className="rs-title">
            {s(TEXT.title)}
          </h1>
          <p className="rs-lead">{s(TEXT.lead)}</p>
        </header>

        <div className="rs-grid">
          {/* Citizen Portal Card */}
          <div className={`rs-column ${running === 'citizen' ? 'is-running' : ''}`}>
          <div className="rs-card-slot">
            {!prefersReducedMotion && (
              <div className="rs-card-snow-zone" aria-hidden="true">
                {CARD_FLAKES.map((f) => (
                  <span
                    key={`c-${f.id}`}
                    className="rs-card-flake"
                    style={{
                      left: f.left,
                      width: `${f.size}px`,
                      height: `${f.size}px`,
                      animationDuration: `${f.duration}s`,
                      animationDelay: `${f.delay}s`,
                    }}
                  />
                ))}
              </div>
            )}

            <div className="rs-card-flipper" ref={(el) => { flippers.current.citizen = el }}>
              <section
                className="rs-card rs-card-front rs-card-citizen"
                aria-labelledby="citizen-portal-title"
                onClick={citizenLogin}
              >
                {/* Collected snow cap resting along the top edge of the card */}
                <div className="rs-snow-cap" aria-hidden="true" />
                <div className="rs-snow-drift rs-snow-drift-a" aria-hidden="true" />
                <div className="rs-snow-drift rs-snow-drift-b" aria-hidden="true" />

                <span className="rs-badge rs-badge-citizen">{s(TEXT.citizenBadge)}</span>
                {lastTag('citizen')}
                <h2 id="citizen-portal-title" className="rs-card-title">
                  {s(TEXT.citizenTitle)}
                </h2>
                <p className="rs-card-desc">{s(TEXT.citizenDesc)}</p>

                <ul className="rs-points">
                  {TEXT.citizenPoints.map((pt) => (
                    <li key={pt[0]}>{s(pt)}</li>
                  ))}
                </ul>

              </section>

              <div className="rs-card rs-card-back rs-card-citizen" aria-hidden="true">
                <div className="rs-snow-cap" />
                <div className="rs-flip-spinner" />
                <p className="rs-flip-label">{s(TEXT.flippingCitizen)}</p>
              </div>
            </div>
          </div>
          <button type="button" ref={(el) => { docks.current.citizen = el }} className={dockClass('citizen')} disabled={running !== null && running !== 'citizen'} onClick={citizenLogin}>
            <span>{s(TEXT.citizenBtn)}</span>
            <span aria-hidden="true">→</span>
          </button>
          <div className="rs-after">
            <button type="button" className="rs-btn-secondary" disabled={running !== null} onClick={() => start('citizen', onSelectCitizenRegister)}>
              {s(TEXT.citizenReg)}
            </button>
          </div>
          </div>

          {/* Official Portal Card */}
          <div className={`rs-column ${running === 'official' ? 'is-running' : ''}`}>
          <div className="rs-card-slot">
            {!prefersReducedMotion && (
              <div className="rs-card-snow-zone" aria-hidden="true">
                {CARD_FLAKES.map((f) => (
                  <span
                    key={`o-${f.id}`}
                    className="rs-card-flake"
                    style={{
                      left: f.left,
                      width: `${f.size}px`,
                      height: `${f.size}px`,
                      animationDuration: `${f.duration + 0.5}s`,
                      animationDelay: `${f.delay - 0.8}s`,
                    }}
                  />
                ))}
              </div>
            )}

            <div className="rs-card-flipper" ref={(el) => { flippers.current.official = el }}>
              <section
                className="rs-card rs-card-front rs-card-official"
                aria-labelledby="official-portal-title"
                onClick={officialLogin}
              >
                {/* Collected snow cap resting along the top edge of the card */}
                <div className="rs-snow-cap" aria-hidden="true" />
                <div className="rs-snow-drift rs-snow-drift-a" aria-hidden="true" />
                <div className="rs-snow-drift rs-snow-drift-b" aria-hidden="true" />

                <span className="rs-badge rs-badge-official">{s(TEXT.officialBadge)}</span>
                {lastTag('official')}
                <h2 id="official-portal-title" className="rs-card-title">
                  {s(TEXT.officialTitle)}
                </h2>
                <p className="rs-card-desc">{s(TEXT.officialDesc)}</p>

                <ul className="rs-points">
                  {TEXT.officialPoints.map((pt) => (
                    <li key={pt[0]}>{s(pt)}</li>
                  ))}
                </ul>

              </section>

              <div className="rs-card rs-card-back rs-card-official" aria-hidden="true">
                <div className="rs-snow-cap" />
                <div className="rs-flip-spinner" />
                <p className="rs-flip-label">{s(TEXT.flippingOfficial)}</p>
              </div>
            </div>
          </div>
          <button type="button" ref={(el) => { docks.current.official = el }} className={dockClass('official')} disabled={running !== null && running !== 'official'} onClick={officialLogin}>
            <span>{s(TEXT.officialBtn)}</span>
            <span aria-hidden="true">→</span>
          </button>
          <div className="rs-after">
            <p className="rs-note">{s(TEXT.officialNote)}</p>
          </div>
          </div>
        </div>
        <p className="rs-emergency">{s(TEXT.emergency)}</p>
      </main>
    </div>
  )
}