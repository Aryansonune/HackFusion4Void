import { useCallback, useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { fetchCitizenGrievanceDetail } from '../../api/intakeClient.ts'
import type { CitizenGrievanceDetail } from '../../types/intake.ts'
import type { CitizenGrievanceSummary } from '../../types/operations.ts'

// Nanded City township, Pune. For Nanded district city use [19.1531, 77.3058].
const CENTER: [number, number] = [18.4601, 73.7858]
const COLORS = { active: '#ff6b00', review: '#d9a404', resolved: '#4f7a00' }
type Kind = keyof typeof COLORS
type Point = [number, number] | null

const kindOf = (s = ''): Kind =>
  /^(RESOLVED|CLOSED|AUTO_RESOLVED)$/i.test(s) ? 'resolved'
    : /REVIEW|HUMAN|TRIAGE|SUBMITTED/i.test(s) ? 'review' : 'active'

// Public OpenStreetMap geocoder: cached, max 1 request/second.
async function geocode(place: string): Promise<Point> {
  const key = `geo:${place.toLowerCase()}`
  try {
    const hit = localStorage.getItem(key)
    if (hit) return JSON.parse(hit)
  } catch { /* storage unavailable */ }
  await new Promise((r) => setTimeout(r, 1100))
  const box = `${CENTER[1] - 0.1},${CENTER[0] + 0.1},${CENTER[1] + 0.1},${CENTER[0] - 0.1}`
  const res = await fetch(
    `https://nominatim.openstreetmap.org/search?format=json&limit=1&countrycodes=in&viewbox=${box}&q=${encodeURIComponent(place)}`,
  )
  if (!res.ok) return null
  const [first] = await res.json()
  const point: Point = first ? [Number(first.lat), Number(first.lon)] : null
  try { localStorage.setItem(key, JSON.stringify(point)) } catch { /* ignore */ }
  return point
}

interface Props {
  token: string
  grievances: CitizenGrievanceSummary[]
  onRefresh: () => void
  onOpen: (id: string) => void
}

export function CitizenHub({ token, grievances, onRefresh, onOpen }: Props) {
  const mapEl = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  const [details, setDetails] = useState<Record<string, CitizenGrievanceDetail>>({})
  const [points, setPoints] = useState<Record<string, Point>>({})
  const [query, setQuery] = useState('')
  const [kind, setKind] = useState<'all' | Kind>('all')
  const [category, setCategory] = useState('all')
  const [sort, setSort] = useState('new')
  const [note, setNote] = useState('')
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!mapEl.current) return
    const m = L.map(mapEl.current, { scrollWheelZoom: false }).setView(CENTER, 15)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© OpenStreetMap contributors', maxZoom: 19,
    }).addTo(m)
    layer.current = L.layerGroup().addTo(m)
    map.current = m
    return () => { m.remove() }
  }, [])

  useEffect(() => {
    let live = true
    ;(async () => {
      setNow(Date.now())
      for (const g of grievances) {
        try {
          const d = await fetchCitizenGrievanceDetail(token, g.grievance_id)
          if (!live) return
          setDetails((v) => ({ ...v, [g.grievance_id]: d }))
          if (!d.broad_location_locality) continue
          const p = await geocode(
            `${d.broad_location_locality}, ${d.broad_location_taluka}, Maharashtra`,
          )
          if (!live) return
          setPoints((v) => ({ ...v, [g.grievance_id]: p }))
        } catch { /* leave this one unmapped */ }
      }
    })()
    return () => { live = false }
  }, [token, grievances])

  const q = query.trim().toLowerCase()
  const due = useCallback(
    (id: string) => Date.parse(details[id]?.sla_due_at ?? '') || Infinity,
    [details],
  )
  const shown = grievances
    .filter((g) => (kind === 'all' || kindOf(g.status) === kind)
      && (category === 'all' || g.policy_category === category)
      && `${g.title} ${g.grievance_id} ${details[g.grievance_id]?.broad_location_locality ?? ''}`
        .toLowerCase().includes(q))
    .sort((a, b) => sort === 'due' ? due(a.grievance_id) - due(b.grievance_id)
      : (sort === 'new' ? -1 : 1) * (Date.parse(a.created_at) - Date.parse(b.created_at)))

  useEffect(() => {
    layer.current?.clearLayers()
    shown.forEach((g) => {
      const p = points[g.grievance_id]
      if (!p || !layer.current) return
      const tip = document.createElement('span')
      tip.textContent = `${g.title} (${g.status})`
      L.circleMarker(p, { radius: 10, color: '#111610', weight: 2, fillColor: COLORS[kindOf(g.status)], fillOpacity: 0.95 })
        .bindTooltip(tip).on('click', () => onOpen(g.grievance_id)).addTo(layer.current)
    })
  })

  const open = grievances.filter((g) => kindOf(g.status) !== 'resolved')
  const overdue = open.filter((g) => due(g.grievance_id) < now).length
  const soon = open.filter((g) => {
    const left = due(g.grievance_id) - now
    return left >= 0 && left < 172800000
  }).length
  const rate = grievances.length
    ? Math.round(((grievances.length - open.length) / grievances.length) * 100) : 0
  const age = open.length
    ? Math.round(open.reduce((s, g) => s + now - Date.parse(g.created_at), 0) / open.length / 86400000) : 0
  const categories = [...new Set(grievances.map((g) => g.policy_category))]
  const unmapped = shown.filter((g) => !points[g.grievance_id]).length

  function exportCsv() {
    const cell = (v: string) => `"${v.replace(/^[=+\-@]/, "'$&").replace(/"/g, '""')}"`
    const rows = [['ID', 'Title', 'Category', 'Status', 'Created'],
      ...shown.map((g) => [g.grievance_id, g.title, g.policy_category, g.status, g.created_at])]
    const url = URL.createObjectURL(new Blob(['\ufeff' + rows.map((r) => r.map(cell).join(',')).join('\n')], { type: 'text/csv' }))
    Object.assign(document.createElement('a'), { href: url, download: 'my-grievances.csv' }).click()
    URL.revokeObjectURL(url)
  }

  function locate() {
    navigator.geolocation.getCurrentPosition(
      (p) => map.current?.setView([p.coords.latitude, p.coords.longitude], 16),
      () => setNote('Location unavailable. Allow location access and try again.'),
    )
  }

  return (
    <div className="hub">
      <section className="cz-card">
        <h2 className="cz-card-title">Nanded City issue map</h2>
        <div className="hub-bar" style={{ margin: '.75rem 0' }}>
          <input aria-label="Search grievances" placeholder="Search title, ID or locality" value={query} onChange={(e) => setQuery(e.target.value)} />
          <select aria-label="Status" value={kind} onChange={(e) => setKind(e.target.value as 'all' | Kind)}>
            <option value="all">All statuses</option><option value="active">Active</option>
            <option value="review">In review</option><option value="resolved">Resolved</option>
          </select>
          <select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="all">All categories</option>
            {categories.map((c) => <option key={c}>{c}</option>)}
          </select>
          <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="new">Newest first</option><option value="old">Oldest first</option><option value="due">Due soonest</option>
          </select>
          <button type="button" className="cz-btn-outline" onClick={locate}>My location</button>
          <button type="button" className="cz-btn-outline" onClick={() => map.current?.setView(CENTER, 15)}>Nanded City</button>
          <button type="button" className="cz-btn-outline" onClick={onRefresh}>Refresh</button>
          <button type="button" className="cz-btn-primary" disabled={!shown.length} onClick={exportCsv}>Download CSV</button>
        </div>
        <div ref={mapEl} className="hub-map" />
        <p className="cz-meta" role="status">
          Pins show the approximate locality, not an exact address.
          {unmapped > 0 && ` ${unmapped} not on the map yet.`} {note} Updated {new Date(now).toLocaleTimeString()}.
        </p>
      </section>

      <div className="hub-grid">
        <section className="cz-card">
          <h2 className="cz-card-title">Your progress</h2>
          <p>{rate}% resolved</p>
          <meter aria-label="Resolution rate" min={0} max={100} value={rate} />
          <p className="cz-meta">{overdue} overdue, {soon} due within 48 hours. Open cases average {age} days old.</p>
        </section>
        <section className="cz-card">
          <h2 className="cz-card-title">By category</h2>
          {categories.map((c) => {
            const n = grievances.filter((g) => g.policy_category === c).length
            return <div key={c}>{c}: {n}<meter aria-label={c} min={0} max={grievances.length} value={n} /></div>
          })}
          {!categories.length && <p className="cz-meta">Report an issue to see it here.</p>}
        </section>
        <section className="cz-card">
          <h2 className="cz-card-title">Matching grievances</h2>
          <ul className="hub-list">
            {shown.map((g) => (
              <li key={g.grievance_id}>
                <button type="button" className="cz-btn-outline" onClick={() => onOpen(g.grievance_id)}>{g.title}</button>
                <button type="button" className="cz-btn-outline" aria-label={`Copy ID ${g.grievance_id}`}
                  onClick={() => navigator.clipboard.writeText(g.grievance_id).then(() => setNote('ID copied.'), () => setNote('Copy failed.'))}>Copy ID</button>
              </li>
            ))}
          </ul>
          {!shown.length && <p className="cz-meta">No grievances match these filters.</p>}
        </section>
      </div>
    </div>
  )
}
