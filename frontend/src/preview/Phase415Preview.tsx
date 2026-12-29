import { useState } from 'react'
import {
  I18N,
  MAP_PINS,
  SAMPLE_QUEUE,
  type LangCode,
  type ScreenId,
} from './previewData.ts'
import './preview.css'

export function Phase415Preview() {
  const [screen, setScreen] = useState<ScreenId>('landing')
  const [lang, setLang] = useState<LangCode>('en')
  const [lowPerf3D, setLowPerf3D] = useState(false)

  // Login state
  const [email, setEmail] = useState('citizen.demo@example.invalid')
  const [password, setPassword] = useState('DemoPass#123')
  const [showPass, setShowPass] = useState(false)
  const [loginError, setLoginError] = useState(false)
  const [loggingIn, setLoggingIn] = useState(false)

  // 4-step registration state
  const [regStep, setRegStep] = useState(1)
  const [category, setCategory] = useState('Water Supply (D002)')
  const [description, setDescription] = useState(
    'No municipal water supply in Ward 4 since yesterday morning.'
  )
  const [selectedPinId, setSelectedPinId] = useState('pin-1')
  const [photoName, setPhotoName] = useState('ward4_valve_photo.jpg')
  const [copied, setCopied] = useState(false)

  // Tracking state
  const [expandedStep, setExpandedStep] = useState<number | null>(1)

  // Officer state
  const [queueFilter, setQueueFilter] = useState('')
  const [recDecision, setRecDecision] = useState<'NONE' | 'APPROVED' | 'REJECTED'>('NONE')
  const [commSent, setCommSent] = useState(false)

  const t = I18N[lang]
  const activePin = MAP_PINS.find((p) => p.id === selectedPinId) ?? MAP_PINS[0]
  const filteredQueue = SAMPLE_QUEUE.filter(
    (q) =>
      q.title.toLowerCase().includes(queueFilter.toLowerCase()) ||
      q.id.toLowerCase().includes(queueFilter.toLowerCase())
  )

  return (
    <div className="p415-root">
      <div className="p415-banner" role="status">
        Phase 4.15 Preview — Pure White + Black Editorial Design. Representative sample data only.
      </div>

      <header className="p415-header">
        <div className="p415-header-inner">
          <strong style={{ fontFamily: "'Plus Jakarta Sans', sans-serif", fontSize: '1.05rem' }}>
            {t.brand}
          </strong>

          <nav className="p415-nav" aria-label="Preview screens">
            {(
              [
                ['landing', t.navHome],
                ['login', t.navLogin],
                ['citizen-home', t.navCitizen],
                ['register', t.navRegister],
                ['tracking', t.navTrack],
                ['officer-dash', t.navOfficer],
                ['case-review', 'AI Review'],
                ['sla-comm', 'SLA & Comm'],
              ] as Array<[ScreenId, string]>
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`p415-nav-btn${screen === id ? ' active' : ''}`}
                onClick={() => setScreen(id)}
              >
                {label}
              </button>
            ))}
          </nav>

          <div style={{ display: 'flex', gap: '0.25rem', alignItems: 'center' }}>
            {(['en', 'hi', 'mr'] as const).map((code) => (
              <button
                key={code}
                type="button"
                className={`p415-nav-btn${lang === code ? ' active' : ''}`}
                onClick={() => setLang(code)}
              >
                {code === 'en' ? 'EN' : code === 'hi' ? 'हिन्दी' : 'मराठी'}
              </button>
            ))}
            <a
              className="p415-btn secondary"
              style={{ minHeight: '34px', padding: '0.25rem 0.65rem' }}
              href="/"
            >
              Exit
            </a>
          </div>
        </div>
      </header>

      <main className="p415-main">
        {/* A. LANDING PAGE */}
        {screen === 'landing' && (
          <div key="landing" className="p415-panel">
            <section className="p415-grid-2" style={{ alignItems: 'center' }}>
              <div>
                <p style={{ fontSize: '0.82rem', fontWeight: 500, color: 'var(--pw-muted)', margin: '0 0 0.6rem' }}>
                  Civic Redressal · English · हिन्दी · मराठी
                </p>
                <h1 style={{ fontSize: '2.35rem', lineHeight: 1.14, marginBottom: '0.9rem' }}>
                  {t.heroTitle}
                </h1>
                <p style={{ color: 'var(--pw-muted)', marginBottom: '1.4rem', maxWidth: '48ch' }}>
                  {t.heroSub}
                </p>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <button
                    type="button"
                    className="p415-btn primary"
                    onClick={() => {
                      setRegStep(1)
                      setScreen('register')
                    }}
                  >
                    {t.registerCta}
                  </button>
                  <button
                    type="button"
                    className="p415-btn secondary"
                    onClick={() => setScreen('tracking')}
                  >
                    {t.trackCta}
                  </button>
                </div>
              </div>

              <div style={{ borderLeft: '1px solid var(--pw-line)', paddingLeft: '1.5rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.65rem' }}>
                  <span style={{ fontSize: '0.82rem', fontWeight: 500, color: 'var(--pw-muted)' }}>
                    {lowPerf3D ? 'Static 2D Street Fallback' : 'Phase 4.15.5 3D Street Hero Boundary'}
                  </span>
                  <button
                    type="button"
                    className="p415-btn secondary"
                    style={{ minHeight: '30px', padding: '0.2rem 0.6rem', fontSize: '0.76rem' }}
                    onClick={() => setLowPerf3D((v) => !v)}
                  >
                    {lowPerf3D ? 'Show 3D' : '2D Fallback'}
                  </button>
                </div>
                <svg
                  viewBox="0 0 320 150"
                  style={{ width: '100%', height: 'auto', display: 'block' }}
                  aria-label="Monochrome low-poly Indian street block with grievance lifecycle pins"
                >
                  <line x1="0" y1="110" x2="320" y2="110" stroke="#111111" strokeWidth="1.5" />
                  <line x1="12" y1="124" x2="308" y2="124" stroke="#111111" strokeDasharray="8 8" strokeWidth="1" opacity="0.35" />
                  <polygon points="24,110 24,66 56,50 88,66 88,110" fill="#FFFFFF" stroke="#111111" strokeWidth="1.2" />
                  <polygon points="104,110 104,72 132,58 160,72 160,110" fill="#FFFFFF" stroke="#111111" strokeWidth="1.2" />
                  <rect x="184" y="44" width="36" height="24" fill="#FFFFFF" stroke="#111111" strokeWidth="1.2" />
                  <line x1="190" y1="68" x2="190" y2="110" stroke="#111111" strokeWidth="1.5" />
                  <line x1="214" y1="68" x2="214" y2="110" stroke="#111111" strokeWidth="1.5" />
                  <line x1="252" y1="48" x2="252" y2="110" stroke="#111111" strokeWidth="1.5" />
                  <circle cx="252" cy="46" r="4" fill="#111111" />
                  <line x1="286" y1="40" x2="286" y2="110" stroke="#111111" strokeWidth="1.5" />
                  <circle cx="56" cy="36" r="7" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
                  <circle cx="132" cy="44" r="7" fill="#525252" />
                  <circle cx="202" cy="28" r="7" fill="#111111" />
                </svg>
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginTop: '0.65rem' }}>
                  <span className="p415-tag">○ {t.statusPending}</span>
                  <span className="p415-tag">◐ {t.statusInProgress}</span>
                  <span className="p415-tag solid">✓ {t.statusResolved}</span>
                </div>
              </div>
            </section>

            <hr className="p415-divider" />

            <section className="p415-grid-3">
              <div>
                <h3 style={{ fontSize: '1rem', marginBottom: '0.35rem' }}>1. Four-Step Intake</h3>
                <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--pw-muted)' }}>
                  Category, map location, optional photo, and explicit citizen confirmation.
                </p>
              </div>
              <div>
                <h3 style={{ fontSize: '1rem', marginBottom: '0.35rem' }}>2. Transparent AI Review</h3>
                <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--pw-muted)' }}>
                  Grounded SOP citations reviewed by human officers before any action.
                </p>
              </div>
              <div>
                <h3 style={{ fontSize: '1rem', marginBottom: '0.35rem' }}>3. SLA Accountability</h3>
                <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--pw-muted)' }}>
                  Immutable submission SLA deadlines tracked transparently.
                </p>
              </div>
            </section>
          </div>
        )}

        {/* B. LOGIN */}
        {screen === 'login' && (
          <section key="login" className="p415-panel" style={{ maxWidth: '420px', margin: '1rem auto' }}>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.3rem' }}>{t.navLogin}</h1>
            <p style={{ margin: '0 0 1.25rem', fontSize: '0.88rem', color: 'var(--pw-muted)' }}>
              Password-based JWT sign-in for Citizens, Officers, and Admins.
            </p>
            <div className="p415-field">
              <label htmlFor="pw-email">Email</label>
              <input id="pw-email" className="p415-input" value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="p415-field">
              <label htmlFor="pw-pass">Password</label>
              <div style={{ display: 'flex', gap: '0.45rem' }}>
                <input
                  id="pw-pass"
                  type={showPass ? 'text' : 'password'}
                  className="p415-input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button type="button" className="p415-btn secondary" onClick={() => setShowPass((s) => !s)}>
                  {showPass ? 'Hide' : 'Show'}
                </button>
              </div>
            </div>
            {loginError && (
              <div
                role="alert"
                style={{
                  padding: '0.65rem 0.8rem',
                  borderRadius: '8px',
                  border: '1px solid var(--pw-danger)',
                  color: 'var(--pw-danger)',
                  fontSize: '0.84rem',
                  marginBottom: '0.9rem',
                }}
              >
                Simulated 401: Invalid email or password.
              </div>
            )}
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button
                type="button"
                className="p415-btn primary"
                style={{ flex: 1 }}
                disabled={loggingIn}
                onClick={() => {
                  setLoggingIn(true)
                  setLoginError(false)
                  window.setTimeout(() => {
                    setLoggingIn(false)
                    setScreen('citizen-home')
                  }, 450)
                }}
              >
                {loggingIn ? 'Signing in…' : 'Sign In'}
              </button>
              <button type="button" className="p415-btn secondary" onClick={() => setLoginError((e) => !e)}>
                Toggle Error
              </button>
            </div>
          </section>
        )}

        {/* C. CITIZEN HOME */}
        {screen === 'citizen-home' && (
          <section key="citizen-home" className="p415-panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '1rem', alignItems: 'center' }}>
              <div>
                <h1 style={{ fontSize: '1.5rem' }}>{t.navCitizen}</h1>
                <p style={{ margin: '0.25rem 0 0', fontSize: '0.88rem', color: 'var(--pw-muted)' }}>
                  {activePin.address}
                </p>
              </div>
              <div style={{ display: 'flex', gap: '0.65rem', flexWrap: 'wrap' }}>
                <button type="button" className="p415-btn primary" onClick={() => { setRegStep(1); setScreen('register') }}>
                  {t.registerCta}
                </button>
                <button type="button" className="p415-btn secondary" onClick={() => setScreen('tracking')}>
                  {t.trackCta}
                </button>
              </div>
            </div>

            <hr className="p415-divider" />

            <h2 style={{ fontSize: '1.1rem', marginBottom: '0.9rem' }}>{t.recentTitle}</h2>
            <div className="p415-table-wrap">
            <table className="p415-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Grievance</th>
                  <th>Location</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><code>#HG-2026-041</code></td>
                  <td>Water Supply</td>
                  <td>Ward 4 · 18.5h left</td>
                  <td><span className="p415-tag">◐ {t.statusInProgress}</span></td>
                </tr>
                <tr>
                  <td><code>#HG-2026-019</code></td>
                  <td>Road Repair</td>
                  <td>Station Rd</td>
                  <td><span className="p415-tag solid">✓ {t.statusResolved}</span></td>
                </tr>
              </tbody>
            </table>
            </div>
          </section>
        )}

        {/* D. FOUR-STEP REGISTRATION + OLA MAPPING */}
        {screen === 'register' && (
          <section key="register" className="p415-panel" style={{ maxWidth: '720px', margin: '0 auto' }}>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '1.25rem' }}>
              {[t.step1, t.step2, t.step3, t.step4].map((lbl, idx) => (
                <span
                  key={lbl}
                  className={`p415-tag ${idx + 1 <= regStep ? 'solid' : ''}`}
                >
                  {idx + 1 < regStep ? '✓' : `${idx + 1}.`} {lbl}
                </span>
              ))}
            </div>

            {regStep === 1 && (
              <div className="p415-field">
                <label htmlFor="pw-cat">1. {t.step1}</label>
                <select id="pw-cat" className="p415-input" value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option>Water Supply (D002)</option>
                  <option>Roads &amp; Potholes (D001)</option>
                  <option>Electricity &amp; Streetlights (D003)</option>
                </select>
              </div>
            )}

            {regStep === 2 && (
              <div>
                <div className="p415-field">
                  <label htmlFor="pw-desc">{t.descLabel}</label>
                  <textarea
                    id="pw-desc"
                    rows={3}
                    className="p415-input"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                  />
                  {description.trim().length < 10 && (
                    <span style={{ fontSize: '0.78rem', color: 'var(--pw-danger)' }}>{t.validationShort}</span>
                  )}
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                  <span style={{ fontSize: '0.86rem', fontWeight: 500 }}>{t.locationLabel} (Static Map Preview)</span>
                  <button type="button" className="p415-btn secondary" onClick={() => setSelectedPinId('pin-1')}>
                    {t.useCurrentLoc}
                  </button>
                </div>

                <div className="p415-map">
                  {MAP_PINS.map((pin) => (
                    <button
                      key={pin.id}
                      type="button"
                      className={`p415-map-pin${selectedPinId === pin.id ? ' selected' : ''}`}
                      style={{ left: `${pin.x}%`, top: `${pin.y}%` }}
                      onClick={() => setSelectedPinId(pin.id)}
                    >
                      {pin.label}
                    </button>
                  ))}
                </div>
                <div style={{ fontSize: '0.84rem', color: 'var(--pw-muted)' }}>
                  Confirmed Address: <strong style={{ color: 'var(--pw-ink)' }}>{activePin.address}</strong>
                </div>
              </div>
            )}

            {regStep === 3 && (
              <div className="p415-field">
                <label htmlFor="pw-photo">3. {t.step3} (Optional Attachment Preview)</label>
                <input id="pw-photo" className="p415-input" value={photoName} onChange={(e) => setPhotoName(e.target.value)} />
                <div style={{ fontSize: '0.84rem', color: 'var(--pw-muted)' }}>
                  Preview ready: <strong style={{ color: 'var(--pw-ink)' }}>{photoName}</strong>
                </div>
              </div>
            )}

            {regStep === 4 && (
              <div style={{ display: 'grid', gap: '0.5rem', fontSize: '0.92rem' }}>
                <h2 style={{ fontSize: '1.1rem', marginBottom: '0.25rem' }}>4. {t.step4}</h2>
                <div><strong>Category:</strong> {category}</div>
                <div><strong>Location:</strong> {activePin.address}</div>
                <div><strong>Description:</strong> {description}</div>
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '1.4rem', borderTop: '1px solid var(--pw-line)', paddingTop: '1rem' }}>
              <button
                type="button"
                className="p415-btn secondary"
                disabled={regStep === 1}
                onClick={() => setRegStep((s) => Math.max(1, s - 1))}
              >
                {t.back}
              </button>
              {regStep < 4 ? (
                <button
                  type="button"
                  className="p415-btn primary"
                  disabled={regStep === 2 && description.trim().length < 10}
                  onClick={() => setRegStep((s) => Math.min(4, s + 1))}
                >
                  {t.next}
                </button>
              ) : (
                <button
                  type="button"
                  className="p415-btn primary"
                  onClick={() => {
                    setCopied(false)
                    setScreen('result')
                  }}
                >
                  {t.submit}
                </button>
              )}
            </div>
          </section>
        )}

        {/* E. SUBMISSION RESULT */}
        {screen === 'result' && (
          <section key="result" className="p415-panel" style={{ maxWidth: '480px', margin: '1rem auto', textAlign: 'center' }}>
            <div className="p415-tick" aria-hidden="true">✓</div>
            <h1 style={{ fontSize: '1.4rem', marginBottom: '0.35rem' }}>Grievance Submitted (Simulated Preview)</h1>
            <p style={{ fontSize: '0.86rem', color: 'var(--pw-muted)', marginTop: 0 }}>
              In production, this confirmation appears only after server commit.
            </p>
            <div style={{ fontSize: '1.2rem', fontWeight: 700, marginBottom: '1rem' }}>#HG-2026-041</div>
            <div style={{ display: 'flex', gap: '0.6rem', justifyContent: 'center', flexWrap: 'wrap' }}>
              <button type="button" className="p415-btn secondary" onClick={() => setCopied(true)}>
                {copied ? '✓ Copied ID' : 'Copy Tracking ID'}
              </button>
              <button type="button" className="p415-btn primary" onClick={() => setScreen('tracking')}>
                {t.trackCta}
              </button>
            </div>
          </section>
        )}

        {/* F. GRIEVANCE TRACKING */}
        {screen === 'tracking' && (
          <section key="tracking" className="p415-panel" style={{ maxWidth: '720px', margin: '0 auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div>
                <h1 style={{ fontSize: '1.35rem' }}>#HG-2026-041 · {activePin.label}</h1>
                <p style={{ margin: '0.2rem 0 0', fontSize: '0.86rem', color: 'var(--pw-muted)' }}>
                  SLA Due: 18.5h remaining
                </p>
              </div>
              <span className="p415-tag">◐ {t.statusInProgress}</span>
            </div>

            <div className="p415-timeline">
              {[
                { title: '1. Submitted (Pending)', cls: '', detail: 'Citizen confirmed draft in EN.' },
                { title: '2. Field Inspection (In Progress)', cls: 'done', detail: 'Assigned to D002 Water Supply team.' },
                { title: '3. Resolved', cls: '', detail: 'Awaiting officer verification & citizen notice.' },
              ].map((item, idx) => (
                <div key={item.title} className={`p415-tl-item ${item.cls}`}>
                  <button
                    type="button"
                    style={{ border: 'none', background: 'none', padding: 0, fontWeight: 600, cursor: 'pointer', color: 'var(--pw-ink)' }}
                    onClick={() => setExpandedStep(expandedStep === idx ? null : idx)}
                  >
                    {item.title} {expandedStep === idx ? '▲' : '▼'}
                  </button>
                  {expandedStep === idx && (
                    <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: 'var(--pw-muted)' }}>
                      {item.detail}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}

        {/* G. OFFICER DASHBOARD */}
        {screen === 'officer-dash' && (
          <section key="officer-dash" className="p415-panel p415-officer-layout">
            <aside className="p415-sidebar" aria-label="Officer navigation">
              <span style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--pw-muted)', marginBottom: '0.3rem' }}>
                OPERATIONS
              </span>
              <button type="button" className="p415-nav-btn active" onClick={() => setScreen('officer-dash')}>
                SLA Queue
              </button>
              <button type="button" className="p415-nav-btn" onClick={() => setScreen('case-review')}>
                Case Review &amp; AI
              </button>
              <button type="button" className="p415-nav-btn" onClick={() => setScreen('sla-comm')}>
                SLA, Disputes &amp; Comm
              </button>
            </aside>

            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
                <div>
                  <h1 style={{ fontSize: '1.35rem' }}>SLA Alerts &amp; Grievance Queue (Sample Data)</h1>
                  <p style={{ margin: '0.2rem 0 0', fontSize: '0.84rem', color: 'var(--pw-muted)' }}>
                    2 Breached · 8 In Progress · 1 Disputed · 19 Resolved
                  </p>
                </div>
                <input
                  type="search"
                  className="p415-input"
                  style={{ maxWidth: '240px', padding: '0.42rem 0.7rem' }}
                  placeholder="Search ID or title…"
                  value={queueFilter}
                  onChange={(e) => setQueueFilter(e.target.value)}
                />
              </div>

              <div className="p415-table-wrap">
              <table className="p415-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Grievance</th>
                    <th>Priority</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredQueue.map((row) => (
                    <tr key={row.id}>
                      <td><code>{row.id}</code></td>
                      <td>{row.title}</td>
                      <td>{row.priority}</td>
                      <td>
                        <span className={`p415-tag ${row.status === 'BREACHED' ? 'critical' : row.status === 'RESOLVED' ? 'solid' : ''}`}>
                          {row.status === 'RESOLVED' ? '✓ ' : '● '}
                          {row.status} · {row.sla}
                        </span>
                      </td>
                      <td>
                        <button type="button" className="p415-btn secondary" style={{ minHeight: '34px', padding: '0.25rem 0.65rem' }} onClick={() => setScreen('case-review')}>
                          Review
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </div>
          </section>
        )}

        {/* H. CASE REVIEW & AI INVESTIGATION */}
        {screen === 'case-review' && (
          <section key="case-review" className="p415-panel p415-grid-2">
            <div>
              <span className="p415-tag">● Citizen Claim</span>
              <h1 style={{ margin: '0.6rem 0 0.35rem', fontSize: '1.25rem' }}>#HG-2026-041 · Water Supply</h1>
              <p style={{ fontSize: '0.9rem', color: 'var(--pw-muted)' }}>{description}</p>
            </div>

            <div style={{ borderLeft: '1px solid var(--pw-line)', paddingLeft: '1.5rem' }}>
              <span className="p415-tag solid">✓ Verified Fact · SOP WATER-01</span>
              <p style={{ fontSize: '0.9rem', margin: '0.65rem 0', borderLeft: '2px solid var(--pw-ink)', paddingLeft: '0.75rem' }}>
                &ldquo;Inspect district distribution valve within 24h for pressure loss reports.&rdquo;
              </p>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button type="button" className="p415-btn primary" onClick={() => setRecDecision('APPROVED')}>
                  {recDecision === 'APPROVED' ? '✓ Approved' : 'Approve Recommendation'}
                </button>
                <button type="button" className="p415-btn secondary" onClick={() => setRecDecision('REJECTED')}>
                  {recDecision === 'REJECTED' ? 'Rejected' : 'Reject'}
                </button>
              </div>
            </div>
          </section>
        )}

        {/* I. SLA, DISPUTES & COMMUNICATION */}
        {screen === 'sla-comm' && (
          <section key="sla-comm" className="p415-panel p415-grid-2">
            <div>
              <h1 style={{ fontSize: '1.2rem', marginBottom: '0.5rem' }}>Citizen Communication Draft</h1>
              <p style={{ fontSize: '0.88rem', color: 'var(--pw-muted)', marginBottom: '1rem' }}>
                Ward 4 valve inspection scheduled today 16:00–18:00. (Mock delivery only.)
              </p>
              <button type="button" className="p415-btn primary" onClick={() => setCommSent(true)}>
                {commSent ? '✓ Mock Sent (Confirmed)' : 'Approve & Send Update'}
              </button>
            </div>

            <div style={{ borderLeft: '1px solid var(--pw-line)', paddingLeft: '1.5rem' }}>
              <h2 style={{ fontSize: '1.1rem', marginBottom: '0.5rem' }}>Workflow, Automation &amp; Evals</h2>
              <ul style={{ margin: 0, paddingLeft: '1.1rem', fontSize: '0.86rem', color: 'var(--pw-muted)' }}>
                <li>LangGraph Workflow: Paused at <code>RECOMMENDATION_REVIEW</code></li>
                <li>Automation Rule: <code>RULE_SLA_BREACHED_ESCALATION</code> (Human-gated)</li>
                <li>AI Eval Benchmark: 15 synthetic cases (<code>4.14.0-synthetic-v1</code>)</li>
              </ul>
            </div>
          </section>
        )}
      </main>

      {/* Mobile Citizen Bottom Navigation */}
      <nav className="p415-mobile-bar" aria-label="Mobile quick navigation">
        <button type="button" className={`p415-nav-btn${screen === 'landing' ? ' active' : ''}`} onClick={() => setScreen('landing')}>
          {t.navHome}
        </button>
        <button type="button" className={`p415-nav-btn${screen === 'register' ? ' active' : ''}`} onClick={() => setScreen('register')}>
          {t.step1}
        </button>
        <button type="button" className={`p415-nav-btn${screen === 'tracking' ? ' active' : ''}`} onClick={() => setScreen('tracking')}>
          {t.navTrack}
        </button>
        <button type="button" className={`p415-nav-btn${screen === 'officer-dash' ? ' active' : ''}`} onClick={() => setScreen('officer-dash')}>
          {t.navOfficer}
        </button>
      </nav>
    </div>
  )
}

export default Phase415Preview
