import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { fetchCitizenGrievanceDetail } from '../../api/intakeClient.ts'
import type { CitizenGrievanceDetail } from '../../types/intake.ts'
import type { CitizenGrievanceSummary } from '../../types/operations.ts'
import { StatusIndicator } from '../ui/index.ts'
import { COPY, type DashboardLang } from './citizenDashboardCopy.ts'

// Nanded City, Pune. For Nanded district city use [19.1531, 77.3058].
const CENTER: [number, number] = [18.4601, 73.7858]
const PALETTE = ['#4f7cff', '#ff8a3d', '#8b5cf6', '#12b5a5', '#ec4899', '#eab308', '#64748b']
const KIND = { active: '#ff8a3d', review: '#8b5cf6', resolved: '#12b5a5' }
type Kind = keyof typeof KIND
type Point = [number, number] | null
const WEEK = 604800000

const kindOf = (s = ''): Kind =>
  /^(RESOLVED|CLOSED|AUTO_RESOLVED)$/i.test(s) ? 'resolved'
    : /REVIEW|HUMAN|TRIAGE|SUBMITTED/i.test(s) ? 'review' : 'active'

async function geocode(place: string): Promise<Point> {
  const key = `geo:${place.toLowerCase()}`
  try { const hit = localStorage.getItem(key); if (hit) return JSON.parse(hit) } catch { /* no storage */ }
  await new Promise((r) => setTimeout(r, 1100))
  const res = await fetch(`https://nominatim.openstreetmap.org/search?format=json&limit=1&countrycodes=in&q=${encodeURIComponent(place)}`)
  if (!res.ok) return null
  const [hit] = await res.json()
  const point: Point = hit ? [Number(hit.lat), Number(hit.lon)] : null
  try { localStorage.setItem(key, JSON.stringify(point)) } catch { /* ignore */ }
  return point
}

function path(values: number[], w: number, h: number, max: number) {
  return values.map((v, i) => `${i ? 'L' : 'M'}${(i / (values.length - 1)) * w},${h - (v / max) * (h - 6) - 3}`).join(' ')
}

function Area({ values, color, max, h }: { values: number[]; color: string; max: number; h: number }) {
  const line = path(values, 600, h, max)
  return (
    <g>
      <path d={`${line} L600,${h} L0,${h}Z`} fill={color} opacity={0.12} />
      <path d={line} fill="none" stroke={color} strokeWidth={2.5} vectorEffect="non-scaling-stroke" />
    </g>
  )
}

function Donut({ title, data }: { title: string; data: { label: string; n: number; color: string }[] }) {
  const total = data.reduce((s, d) => s + d.n, 0)
  const slices = data
    .filter((d) => d.n)
    .reduce<Array<{ label: string; color: string; pct: number; offset: number }>>((acc, d) => {
      const used = acc.reduce((sum, item) => sum + item.pct, 0)
      const pct = (d.n / total) * 100
      acc.push({ label: d.label, color: d.color, pct, offset: 25 - used })
      return acc
    }, [])
  return (
    <section>
      <h2>{title}</h2>
      <div className="db-donut">
        <svg viewBox="0 0 42 42" width="150" height="150" role="img" aria-label={title}>
          <circle cx="21" cy="21" r="15.9" fill="none" stroke="#eef0f3" strokeWidth="6" />
          {slices.map((s) => (
            <circle
              key={s.label}
              cx="21"
              cy="21"
              r="15.9"
              fill="none"
              stroke={s.color}
              strokeWidth="6"
              strokeDasharray={`${s.pct} ${100 - s.pct}`}
              strokeDashoffset={s.offset}
            />
          ))}
          <text x="21" y="23.5" textAnchor="middle" fontSize="7" fontWeight="700">{total}</text>
        </svg>
        <ul>
          {data.map((d) => <li key={d.label}><i style={{ background: d.color }} />{d.label}<b>{d.n}</b></li>)}
        </ul>
      </div>
    </section>
  )
}

interface Props {
  token: string
  lang: DashboardLang
  grievances: CitizenGrievanceSummary[]
  loading: boolean
  error: string | null
  onRetry: () => void
  onStartRegister: (preset?: string) => void
  onOpen: (id: string) => void
}

export function CitizenDashboard({ token, lang, grievances, loading, error, onRetry, onStartRegister, onOpen }: Props) {
  const copy = COPY[lang] ?? COPY.en
  const el = useRef<HTMLDivElement>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  const [details, setDetails] = useState<Record<string, CitizenGrievanceDetail>>({})
  const [points, setPoints] = useState<Record<string, Point>>({})
  const [tab, setTab] = useState<'all' | Kind>('all')
  const [now] = useState(() => Date.now())

  useEffect(() => {
    if (!el.current) return
    const map = L.map(el.current, { scrollWheelZoom: false }).setView(CENTER, 15)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors' }).addTo(map)
    layer.current = L.layerGroup().addTo(map)
    return () => { map.remove() }
  }, [])

  useEffect(() => {
    let live = true
    ;(async () => {
      for (const g of grievances) {
        try {
          const d = await fetchCitizenGrievanceDetail(token, g.grievance_id)
          if (!live) return
          setDetails((v) => ({ ...v, [g.grievance_id]: d }))
          if (!d.broad_location_locality) continue
          const p = await geocode(`${d.broad_location_locality}, ${d.broad_location_taluka}, Maharashtra`)
          if (!live) return
          setPoints((v) => ({ ...v, [g.grievance_id]: p }))
        } catch { /* stays unmapped */ }
      }
    })()
    return () => { live = false }
  }, [token, grievances])

  useEffect(() => {
    layer.current?.clearLayers()
    grievances.forEach((g) => {
      const p = points[g.grievance_id]
      if (p && layer.current && (tab === 'all' || kindOf(g.status) === tab)) {
        L.circleMarker(p, { radius: 9, color: '#fff', weight: 2, fillColor: KIND[kindOf(g.status)], fillOpacity: 1 })
          .on('click', () => onOpen(g.grievance_id)).addTo(layer.current)
      }
    })
  })

  const count = (k: Kind) => grievances.filter((g) => kindOf(g.status) === k).length
  // Running totals over the last 12 weeks, from real creation dates
  const trend = (list: CitizenGrievanceSummary[]) =>
    Array.from({ length: 12 }, (_, i) => list.filter((g) => Date.parse(g.created_at) <= now - (11 - i) * WEEK).length)
  const top = Math.max(1, grievances.length)
  const stats = [
    { label: copy.allLabel, list: grievances, color: PALETTE[0] },
    { label: copy.activeLabel, list: grievances.filter((g) => kindOf(g.status) === 'active'), color: KIND.active },
    { label: copy.reviewLabel, list: grievances.filter((g) => kindOf(g.status) === 'review'), color: KIND.review },
    { label: copy.resolvedLabel, list: grievances.filter((g) => kindOf(g.status) === 'resolved'), color: KIND.resolved },
  ]
  const categories = [...new Set(grievances.map((g) => g.policy_category))].map((c, i) => ({
    label: c, n: grievances.filter((g) => g.policy_category === c).length, color: PALETTE[i % PALETTE.length],
  }))
  const rows = grievances.filter((g) => tab === 'all' || kindOf(g.status) === tab)
  const resolved = grievances.find((g) => g.status.toUpperCase() === 'RESOLVED')
  const date = (iso?: string | null) => iso ? new Date(iso).toLocaleDateString(undefined, { day: '2-digit', month: 'short' }) : '—'

  return (
    <div className="db">
      <p className="db-alert">{copy.emergency}</p>
      {error && <p role="alert">{error} <button type="button" className="db-tab" onClick={onRetry}>Retry</button></p>}
      {resolved && (
        <p className="db-action">{copy.actionNeededTitle}: {resolved.title}. {copy.actionNeededQuestion}
          <button type="button" className="db-tab" onClick={() => onOpen(resolved.grievance_id)}>{copy.viewDetails}</button></p>
      )}

      <div className="db-stats">
        {stats.map((s) => (
          <div key={s.label}>
            <span>{s.label}</span>
            <strong>{loading ? '—' : s.list.length}</strong>
            <svg viewBox="0 0 600 120" preserveAspectRatio="none" aria-hidden="true">
              <Area values={trend(s.list)} color={s.color} max={top} h={120} />
            </svg>
          </div>
        ))}
      </div>

      <div className="db-row">
        <section>
          <h2>Grievances over 12 weeks</h2>
          <p className="db-key"><i style={{ background: PALETTE[0] }} />Reported <i style={{ background: KIND.resolved }} />Of those, now resolved</p>
          <svg className="db-chart" viewBox="0 0 600 180" preserveAspectRatio="none" role="img" aria-label="Running total of grievances">
            {[45, 90, 135, 179].map((y) => <line key={y} x1="0" x2="600" y1={y} y2={y} stroke="#eef0f3" />)}
            <Area values={trend(grievances)} color={PALETTE[0]} max={top} h={180} />
            <Area values={trend(stats[3].list)} color={KIND.resolved} max={top} h={180} />
          </svg>
        </section>
        <Donut title="By category" data={categories} />
      </div>

      <div className="db-row">
        <section>
          <h2>Nanded City map</h2>
          <div ref={el} className="db-map" />
          <p className="db-key">Pins show approximate locality, not an exact address.</p>
        </section>
        <Donut title="By status" data={(['active', 'review', 'resolved'] as const).map((k, i) => ({ label: stats[i + 1].label, n: count(k), color: KIND[k] }))} />
      </div>

      <section>
        <h2>{copy.categoriesTitle}</h2>
        <div className="db-tabs">
          {copy.categories.map((c) => <button key={c.key} type="button" className="db-tab" onClick={() => onStartRegister(c.key)}>{c.label}</button>)}
        </div>
      </section>

      <section>
        <h2>{copy.recentTitle}</h2>
        <div className="db-tabs">
          {(['all', 'active', 'review', 'resolved'] as const).map((k, i) => (
            <button key={k} type="button" className="db-tab" aria-pressed={tab === k} onClick={() => setTab(k)}>{stats[i].label}</button>
          ))}
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>Issue</th><th>Status</th><th>Category</th><th>Department</th><th>Locality</th><th>Reported</th><th>{copy.expectedSla}</th></tr></thead>
            <tbody>
              {rows.map((g) => {
                const d = details[g.grievance_id]
                const late = d?.sla_due_at && Date.parse(d.sla_due_at) < now && kindOf(g.status) !== 'resolved'
                return (
                  <tr key={g.grievance_id}>
                    <td><button type="button" className="db-link" onClick={() => onOpen(g.grievance_id)}>{g.title}</button><small>{g.grievance_id}</small></td>
                    <td><StatusIndicator status={g.status} /></td>
                    <td>{g.policy_category}</td>
                    <td>{d?.policy_department_name ?? '—'}</td>
                    <td>{d?.broad_location_locality ?? '—'}</td>
                    <td>{date(g.created_at)}</td>
                    <td style={late ? { color: '#d9480f', fontWeight: 700 } : undefined}>{date(d?.sla_due_at)}{late ? ` ${copy.overdue}` : ''}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {!loading && !rows.length && <p>No grievances here yet. <button type="button" className="db-tab" onClick={() => onStartRegister()}>Report an issue</button></p>}
      </section>
    </div>
  )
}
