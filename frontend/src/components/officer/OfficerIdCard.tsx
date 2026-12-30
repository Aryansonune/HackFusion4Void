import './OfficerIDCard.css'

interface OfficerIdCardProps {
  name: string
  email: string
  department: string
  role?: 'OFFICER' | 'ADMIN'
  motto?: string
}

export function OfficerIdCard({
  name,
  email,
  department,
  role = 'OFFICER',
  motto = 'Public Trust · Timely Resolution',
}: OfficerIdCardProps) {
  const initials = name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('') || 'OF'

  return (
    <div className="ofc-id-stage" aria-label="Officer Identity Card">
      <div className="ofc-id-lanyard" aria-hidden="true">
        <span className="ofc-id-clip" />
      </div>

      <div className="ofc-id-rotator">
        {/* FRONT FACE */}
        <article className="ofc-id-face ofc-id-front">
          <div className="ofc-id-sheen" aria-hidden="true" />

          <header className="ofc-id-head">
            <span className="ofc-id-org">HackFusion 4.0</span>
            <span className="ofc-id-role-pill">{role}</span>
          </header>

          <div className="ofc-id-photo-ring" aria-hidden="true">
            <svg
              className="ofc-id-clay-avatar"
              viewBox="0 0 120 120"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
            >
              <defs>
                <radialGradient id="clayBg" cx="35%" cy="30%" r="75%">
                  <stop offset="0%" stopColor="#ffffff" />
                  <stop offset="100%" stopColor="#dff5a8" />
                </radialGradient>
                <linearGradient id="claySkin" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#ffd8bd" />
                  <stop offset="100%" stopColor="#f2b895" />
                </linearGradient>
                <linearGradient id="clayCoat" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#2c3e2a" />
                  <stop offset="100%" stopColor="#111610" />
                </linearGradient>
                <linearGradient id="clayTie" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#d8ff5e" />
                  <stop offset="100%" stopColor="#8cc600" />
                </linearGradient>
              </defs>
              <circle cx="60" cy="60" r="58" fill="url(#clayBg)" />
              {/* Shoulders / Coat */}
              <path
                d="M20 116 C22 86, 40 76, 60 76 C80 76, 98 86, 100 116 Z"
                fill="url(#clayCoat)"
              />
              {/* Shirt Collar & Lime Tie */}
              <path d="M49 77 L60 95 L71 77 Z" fill="#f7faf3" />
              <path d="M57 82 L63 82 L65 102 L60 110 L55 102 Z" fill="url(#clayTie)" />
              {/* Neck */}
              <rect x="52" y="64" width="16" height="16" rx="8" fill="#eeb08c" />
              {/* Clay Head */}
              <ellipse cx="60" cy="48" rx="22" ry="24" fill="url(#claySkin)" />
              {/* Hair Cap */}
              <path
                d="M38 45 C37 26, 51 19, 63 20 C76 21, 83 31, 82 45 C79 34, 70 31, 60 31 C49 31, 42 35, 38 45 Z"
                fill="#1d241b"
              />
              {/* Subtle Eyes & Smile */}
              <circle cx="52" cy="49" r="2.6" fill="#1d241b" />
              <circle cx="68" cy="49" r="2.6" fill="#1d241b" />
              <path
                d="M53 58 Q60 63 67 58"
                stroke="#9e5e3f"
                strokeWidth="2.4"
                strokeLinecap="round"
                fill="none"
              />
              {/* Cheek Blush */}
              <ellipse cx="45" cy="54" rx="4" ry="2.2" fill="#f49d86" opacity="0.55" />
              <ellipse cx="75" cy="54" rx="4" ry="2.2" fill="#f49d86" opacity="0.55" />
            </svg>
          </div>

          <div className="ofc-id-info">
            <strong className="ofc-id-name">{name}</strong>
            <span className="ofc-id-dept">{department}</span>
          </div>

          <footer className="ofc-id-motto">
            “{motto}”
          </footer>
        </article>

        {/* BACK FACE */}
        <article className="ofc-id-face ofc-id-back" aria-hidden="true">
          <div className="ofc-id-stripe" />
          <div className="ofc-id-back-body">
            <span className="ofc-id-back-badge">{initials}</span>
            <strong>Official Portal Credential</strong>
            <p className="ofc-id-email">{email}</p>
            <div className="ofc-id-meta">
              <div>
                <span>Department</span>
                <b>{department}</b>
              </div>
              <div>
                <span>Access</span>
                <b>{role} DESK</b>
              </div>
            </div>
            <p className="ofc-id-note">
              Authorized civic grievance redressal personnel. All actions are logged.
            </p>
          </div>
          <div className="ofc-id-barcode" />
        </article>
      </div>
    </div>
  )
}