import type { MotionValue } from 'motion/react'
import { useMotionValueEvent } from 'motion/react'
import { useCallback, useEffect, useRef } from 'react'

interface GlassShatterCanvasProps {
  beforeSrc: string
  afterSrc: string
  progress: MotionValue<number>
  reducedMotion: boolean
}

interface ShardCell {
  cx: number
  cy: number
  poly: Array<[number, number]>
  vx: number
  vy: number
  rotSpeed: number
  threshold: number
}

function buildVoronoiShards(cols: number, rows: number): ShardCell[] {
  // Deterministic jittered Voronoi seeds on normalized [0..1] x [0..1] space
  const seeds: Array<{ x: number; y: number }> = []
  for (let r = 0; r < rows; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      const hash1 = Math.sin((r * 13 + c * 37 + 1) * 12.9898) * 43758.5453
      const hash2 = Math.sin((r * 29 + c * 17 + 3) * 78.233) * 43758.5453
      const jx = (hash1 - Math.floor(hash1) - 0.5) * (0.65 / cols)
      const jy = (hash2 - Math.floor(hash2) - 0.5) * (0.65 / rows)
      seeds.push({
        x: Math.min(0.98, Math.max(0.02, (c + 0.5) / cols + jx)),
        y: Math.min(0.98, Math.max(0.02, (r + 0.5) / rows + jy)),
      })
    }
  }

  // Approximate each Voronoi cell by sampling boundary angles & bisecting nearest neighbors
  const cells: ShardCell[] = []
  const sampleGridW = 64
  const sampleGridH = 36
  const buckets: Array<Array<[number, number]>> = seeds.map(() => [])

  for (let gy = 0; gy <= sampleGridH; gy += 1) {
    const py = gy / sampleGridH
    for (let gx = 0; gx <= sampleGridW; gx += 1) {
      const px = gx / sampleGridW
      let bestIdx = 0
      let bestDist = Infinity
      for (let i = 0; i < seeds.length; i += 1) {
        const dx = px - seeds[i].x
        const dy = py - seeds[i].y
        const d = dx * dx + dy * dy
        if (d < bestDist) {
          bestDist = d
          bestIdx = i
        }
      }
      buckets[bestIdx].push([px, py])
    }
  }

  for (let i = 0; i < seeds.length; i += 1) {
    const pts = buckets[i]
    if (pts.length < 3) continue
    const s = seeds[i]
    // Compute convex hull of cell sample points for clean crisp polygon shard
    const sorted = [...pts].sort((a, b) => (a[0] === b[0] ? a[1] - b[1] : a[0] - b[0]))
    const cross = (o: [number, number], a: [number, number], b: [number, number]) =>
      (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    const lower: Array<[number, number]> = []
    for (const p of sorted) {
      while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) {
        lower.pop()
      }
      lower.push(p)
    }
    const upper: Array<[number, number]> = []
    for (let k = sorted.length - 1; k >= 0; k -= 1) {
      const p = sorted[k]
      while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) {
        upper.pop()
      }
      upper.push(p)
    }
    lower.pop()
    upper.pop()
    const hull = [...lower, ...upper]
    if (hull.length < 3) continue

    const dx = s.x - 0.5
    const dy = s.y - 0.55
    const dist = Math.hypot(dx, dy)
    const angle = Math.atan2(dy, dx)
    const speed = 0.22 + (1 - Math.min(1, dist)) * 0.35

    cells.push({
      cx: s.x,
      cy: s.y,
      poly: hull,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed + 0.16,
      rotSpeed: ((i % 2 === 0 ? 1 : -1) * (0.25 + (i % 5) * 0.08)),
      threshold: 0.16 + dist * 0.26,
    })
  }

  return cells
}

export default function GlassShatterCanvas({
  beforeSrc,
  afterSrc,
  progress,
  reducedMotion,
}: GlassShatterCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const beforeImgRef = useRef<HTMLImageElement | null>(null)
  const afterImgRef = useRef<HTMLImageElement | null>(null)
  const shardsRef = useRef<ShardCell[]>(buildVoronoiShards(7, 4))
  const rafRef = useRef<number | null>(null)

  const drawFrame = useCallback(
    (p: number) => {
      const canvas = canvasRef.current
      const beforeImg = beforeImgRef.current
      const afterImg = afterImgRef.current
      if (!canvas || !beforeImg || !afterImg || !beforeImg.complete || !afterImg.complete) return

      const ctx = canvas.getContext('2d')
      if (!ctx) return

      const w = canvas.width
      const h = canvas.height
      ctx.clearRect(0, 0, w, h)

      // Always draw AFTER underneath
      ctx.drawImage(afterImg, 0, 0, w, h)

      if (reducedMotion) {
        if (p < 0.5) {
          ctx.globalAlpha = 1 - p * 2
          ctx.drawImage(beforeImg, 0, 0, w, h)
          ctx.globalAlpha = 1
        }
        return
      }

      if (p <= 0.12) {
        ctx.drawImage(beforeImg, 0, 0, w, h)
        return
      }

      if (p >= 0.9) {
        return
      }

      const shards = shardsRef.current
      const crackIntensity = Math.min(1, Math.max(0, (p - 0.12) / 0.2))

      for (const shard of shards) {
        const localT = Math.max(0, Math.min(1, (p - shard.threshold) / 0.48))
        if (localT >= 1) continue

        const ease = localT * localT * (3 - 2 * localT)
        const cxPx = shard.cx * w
        const cyPx = shard.cy * h
        const tx = shard.vx * ease * w * 0.45
        const ty = shard.vy * ease * h * 0.55
        const rot = shard.rotSpeed * ease
        const scale = 1 - ease * 0.22

        ctx.save()
        ctx.globalAlpha = 1 - ease * 0.95
        ctx.translate(cxPx + tx, cyPx + ty)
        ctx.rotate(rot)
        ctx.scale(scale, scale)
        ctx.translate(-cxPx, -cyPx)

        ctx.beginPath()
        shard.poly.forEach(([px, py], idx) => {
          const x = px * w
          const y = py * h
          if (idx === 0) ctx.moveTo(x, y)
          else ctx.lineTo(x, y)
        })
        ctx.closePath()
        ctx.clip()
        ctx.drawImage(beforeImg, 0, 0, w, h)

        // Subtle warm-ivory glass fracture edge highlight
        ctx.strokeStyle = `rgba(255, 253, 249, ${0.42 * crackIntensity})`
        ctx.lineWidth = Math.max(1.2, w * 0.0018)
        ctx.stroke()
        ctx.restore()
      }
    },
    [reducedMotion],
  )

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    const rect = canvas.getBoundingClientRect()
    canvas.width = Math.max(640, Math.floor((rect.width || 960) * dpr))
    canvas.height = Math.max(360, Math.floor((rect.height || 540) * dpr))

    let loaded = 0
    const onLoad = () => {
      loaded += 1
      if (loaded >= 2) {
        drawFrame(progress.get())
      }
    }

    const bImg = new Image()
    const aImg = new Image()
    beforeImgRef.current = bImg
    afterImgRef.current = aImg
    bImg.onload = onLoad
    aImg.onload = onLoad
    bImg.src = beforeSrc
    aImg.src = afterSrc

    return () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current)
      }
    }
  }, [beforeSrc, afterSrc, drawFrame, progress])

  useMotionValueEvent(progress, 'change', (latest) => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current)
    }
    rafRef.current = window.requestAnimationFrame(() => {
      drawFrame(latest)
    })
  })

  return (
    <canvas
      ref={canvasRef}
      className="hf-scene-canvas"
      aria-label="Scroll-driven glass fracture transition between before and after neighbourhood scenes"
    />
  )
}
