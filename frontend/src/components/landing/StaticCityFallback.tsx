export function StaticCityFallback() {
  return (
    <svg
      className="lp-city-svg"
      viewBox="0 0 640 400"
      role="img"
      aria-label="Monochrome architectural illustration of a civic neighbourhood"
    >
      <rect width="640" height="400" fill="#FFFFFF" />
      {/* Horizon & street grid */}
      <line x1="24" y1="322" x2="616" y2="322" stroke="#111111" strokeWidth="2" />
      <line x1="60" y1="348" x2="580" y2="348" stroke="#D4D4D4" strokeWidth="1.2" />
      <line x1="120" y1="370" x2="520" y2="370" stroke="#E5E5E5" strokeWidth="1.2" />

      {/* Left residential blocks */}
      <rect x="64" y="218" width="72" height="104" fill="#FFFFFF" stroke="#111111" strokeWidth="1.6" />
      <line x1="80" y1="240" x2="120" y2="240" stroke="#525252" strokeWidth="1.4" />
      <line x1="80" y1="262" x2="120" y2="262" stroke="#525252" strokeWidth="1.4" />
      <line x1="80" y1="284" x2="120" y2="284" stroke="#525252" strokeWidth="1.4" />

      <rect x="148" y="170" width="84" height="152" fill="#FFFFFF" stroke="#111111" strokeWidth="1.6" />
      <rect x="166" y="192" width="16" height="22" fill="none" stroke="#525252" strokeWidth="1.3" />
      <rect x="198" y="192" width="16" height="22" fill="none" stroke="#525252" strokeWidth="1.3" />
      <rect x="166" y="230" width="16" height="22" fill="none" stroke="#525252" strokeWidth="1.3" />
      <rect x="198" y="230" width="16" height="22" fill="none" stroke="#525252" strokeWidth="1.3" />

      {/* Central Civic Hall */}
      <rect x="252" y="118" width="136" height="204" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
      <polygon points="244,118 320,74 396,118" fill="#FFFFFF" stroke="#111111" strokeWidth="2" />
      <line x1="276" y1="148" x2="276" y2="296" stroke="#111111" strokeWidth="1.5" />
      <line x1="304" y1="148" x2="304" y2="296" stroke="#111111" strokeWidth="1.5" />
      <line x1="336" y1="148" x2="336" y2="296" stroke="#111111" strokeWidth="1.5" />
      <line x1="364" y1="148" x2="364" y2="296" stroke="#111111" strokeWidth="1.5" />
      <rect x="304" y="264" width="32" height="58" fill="#111111" />

      {/* Right municipal & utility structures */}
      <rect x="408" y="182" width="88" height="140" fill="#FFFFFF" stroke="#111111" strokeWidth="1.6" />
      <line x1="426" y1="208" x2="478" y2="208" stroke="#525252" strokeWidth="1.4" />
      <line x1="426" y1="234" x2="478" y2="234" stroke="#525252" strokeWidth="1.4" />
      <line x1="426" y1="260" x2="478" y2="260" stroke="#525252" strokeWidth="1.4" />

      {/* Water tower / civic infrastructure */}
      <line x1="528" y1="196" x2="518" y2="322" stroke="#111111" strokeWidth="1.6" />
      <line x1="564" y1="196" x2="574" y2="322" stroke="#111111" strokeWidth="1.6" />
      <line x1="523" y1="258" x2="569" y2="258" stroke="#525252" strokeWidth="1.3" />
      <rect x="514" y="148" width="64" height="48" rx="4" fill="#FFFFFF" stroke="#111111" strokeWidth="1.8" />
    </svg>
  )
}
