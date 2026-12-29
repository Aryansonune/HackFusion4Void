export interface AnnotationPoint {
  id: string
  label: string
  x: number
  y: number
  focal?: boolean
}

const BEFORE_ANNOTATIONS: readonly AnnotationPoint[] = [
  { id: 'potholes', label: '1. Potholes', x: 22, y: 42 },
  { id: 'water-leak', label: '2. Water leakage', x: 43, y: 38 },
  { id: 'fallen-wire', label: '3. Fallen electric wire', x: 58, y: 58 },
  { id: 'dead-light', label: '4. Broken streetlight', x: 69, y: 24 },
  { id: 'garbage', label: '5. Garbage overflow', x: 87, y: 41 },
  { id: 'blocked-drain', label: '6. Blocked drain', x: 11, y: 62 },
  { id: 'citizen-report', label: 'Citizen reporting on portal', x: 36, y: 79, focal: true },
] as const

const AFTER_ANNOTATIONS: readonly AnnotationPoint[] = [
  { id: 'road-repaired', label: '1. Road repaired', x: 22, y: 44 },
  { id: 'leak-fixed', label: '2. Water leakage fixed', x: 44, y: 41 },
  { id: 'wire-restored', label: '3. Electric wire restored safely', x: 57, y: 59 },
  { id: 'light-working', label: '4. Streetlight functioning', x: 69, y: 31 },
  { id: 'area-cleaned', label: '5. Garbage removed', x: 88, y: 41 },
  { id: 'drain-cleared', label: '6. Drain cleared', x: 11, y: 62 },
  { id: 'citizen-confirmed', label: 'Complaint resolved and confirmed.', x: 38, y: 78, focal: true },
] as const

interface CivicProblemAnnotationsProps {
  mode: 'before' | 'after'
  visible: boolean
}

export function CivicProblemAnnotations({ mode, visible }: CivicProblemAnnotationsProps) {
  const items = mode === 'before' ? BEFORE_ANNOTATIONS : AFTER_ANNOTATIONS
  if (!visible) return null

  return (
    <>
      {/* Desktop / Tablet positioned callouts */}
      <div
        className="hf-ann-layer"
        aria-label={mode === 'before' ? 'Reported civic problems' : 'Resolved civic issues'}
      >
        {items.map((item) => (
          <div
            key={item.id}
            className={`hf-ann-pin ${mode} ${item.focal ? 'focal' : ''}`}
            style={{ left: `${item.x}%`, top: `${item.y}%` }}
          >
            <span className="hf-ann-dot" aria-hidden="true" />
            <span>{item.label}</span>
          </div>
        ))}
      </div>

      {/* Mobile compact legend below image */}
      <div
        className="hf-ann-mobile-legend"
        aria-label={mode === 'before' ? 'Reported civic problems list' : 'Resolved civic issues list'}
      >
        {items.map((item) => (
          <div key={item.id} className={`hf-ann-mobile-item ${mode}`}>
            <span className="hf-ann-dot" aria-hidden="true" />
            <span>{item.label}</span>
          </div>
        ))}
      </div>
    </>
  )
}
