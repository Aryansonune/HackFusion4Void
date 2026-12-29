import { useEffect, useRef } from 'react'

interface LiquidGreenCanvasProps {
  mode: 'login' | 'register'
  reducedMotion: boolean
  splashTrigger?: number
}

// Damped spring surface · 120Hz (exact tide.js formula)
const DT = 1 / 120

interface SpringNode {
  x: number
  v: number
}

function relax(node: SpringNode, left: number, right: number, forcing: number) {
  const laplacian = left + right - 2 * node.x
  const force = forcing - 70 * node.x + 210 * laplacian
  node.v += (force - 10.5 * node.v) * DT
  node.x += node.v * DT
}

export function LiquidGreenCanvas({
  mode,
  reducedMotion,
  splashTrigger = 0,
}: LiquidGreenCanvasProps) {
  const svgRef = useRef<SVGSVGElement | null>(null)
  const pathRef = useRef<SVGPathElement | null>(null)
  const sphereGroupRef = useRef<SVGGElement | null>(null)

  const nodesRef = useRef<SpringNode[]>(
    Array.from({ length: 28 }, () => ({ x: 0, v: 0 }))
  )

  // Track which side the liquid panel sits on (0 = left, 1 = right)
  const sideRef = useRef(mode === 'register' ? 1 : 0)
  const sideVelRef = useRef(0)
  const modeRef = useRef(mode)

  const pointerRef = useRef({ x: -999, y: -999, vx: 0, active: false })
  const lastPointerXRef = useRef<number | null>(null)

  useEffect(() => {
    modeRef.current = mode
    if (reducedMotion) {
      sideRef.current = mode === 'register' ? 1 : 0
      return
    }
    // Kick a liquid ripple when sliding sides
    const nodes = nodesRef.current
    const dir = mode === 'register' ? 1 : -1
    for (let i = 0; i < nodes.length; i += 1) {
      const t = i / (nodes.length - 1)
      const curve = Math.sin(t * Math.PI)
      nodes[i].v += dir * 680 * curve
    }
  }, [mode, reducedMotion, splashTrigger])

  useEffect(() => {
    const svg = svgRef.current
    const wavePath = pathRef.current
    const sphereGroup = sphereGroupRef.current
    if (!svg || !wavePath) return

    const card = svg.closest('.hf-auth-card') as HTMLElement | null
    const nodes = nodesRef.current
    const NODE_COUNT = nodes.length

    const onPointerMove = (e: PointerEvent) => {
      if (!card) return
      const rect = card.getBoundingClientRect()
      const px = e.clientX - rect.left
      const py = e.clientY - rect.top

      pointerRef.current.vx =
        lastPointerXRef.current === null ? 0 : (px - lastPointerXRef.current) * 6
      lastPointerXRef.current = px
      pointerRef.current.x = px
      pointerRef.current.y = py
      pointerRef.current.active = true
    }

    const onPointerLeave = () => {
      pointerRef.current.active = false
      lastPointerXRef.current = null
    }

    if (card && !reducedMotion) {
      card.addEventListener('pointermove', onPointerMove)
      card.addEventListener('pointerleave', onPointerLeave)
    }

    const renderWave = (width: number, height: number) => {
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`)
      const side = sideRef.current // 0 = left panel, 1 = right panel
      const stepY = height / (NODE_COUNT - 1)

      // Edge position moves smoothly from 48% (when on left) to 52% (when on right)
      const edgeBaseX = width * (0.48 + side * 0.04)

      const pts = nodes.map((n, i) => {
        const t = i / (NODE_COUNT - 1)
        // Natural gentle organic S-bow so it never looks like a stiff rectangle
        const naturalBow = Math.sin(t * Math.PI * 1.65 - 0.55) * 18
        return {
          x: edgeBaseX + n.x + naturalBow,
          y: i * stepY,
        }
      })

      // Build smooth curved edge
      let edgeD = ''
      for (let i = 0; i < pts.length - 1; i += 1) {
        const mx = (pts[i].x + pts[i + 1].x) / 2
        const my = (pts[i].y + pts[i + 1].y) / 2
        edgeD += ` Q ${pts[i].x.toFixed(2)} ${pts[i].y.toFixed(2)}, ${mx.toFixed(2)} ${my.toFixed(2)}`
      }
      const last = pts[pts.length - 1]

      let d = ''
      if (side < 0.5) {
        // Fill LEFT side smoothly up to the curved wave edge
        d = `M 0 0 L ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}${edgeD} L ${last.x.toFixed(2)} ${height} L 0 ${height} Z`
      } else {
        // Fill RIGHT side smoothly from the curved wave edge to the right edge
        d = `M ${width} 0 L ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}${edgeD} L ${last.x.toFixed(2)} ${height} L ${width} ${height} Z`
      }

      wavePath.setAttribute('d', d)

      // Slide the 3D spheres smoothly with the liquid panel
      if (sphereGroup) {
        const shiftX = side * (width * 0.52)
        sphereGroup.setAttribute('transform', `translate(${shiftX.toFixed(2)}, 0)`)
      }
    }

    let rafId: number | null = null
    let accumulator = 0
    let lastTime = performance.now()

    const loop = (now: number) => {
      const rect = card?.getBoundingClientRect() ?? svg.getBoundingClientRect()
      const width = Math.max(320, rect.width || 820)
      const height = Math.max(320, rect.height || 490)
      const stepY = height / (NODE_COUNT - 1)

      if (reducedMotion) {
        sideRef.current = modeRef.current === 'register' ? 1 : 0
        renderWave(width, height)
        return
      }

      const frameDt = Math.min(0.05, (now - lastTime) / 1000)
      lastTime = now
      accumulator += frameDt

      const targetSide = modeRef.current === 'register' ? 1 : 0

      while (accumulator >= DT) {
        // Smooth spring slide between left (0) and right (1)
        const sideForce = (targetSide - sideRef.current) * 58
        sideVelRef.current = (sideVelRef.current + sideForce * DT) * 0.88
        sideRef.current += sideVelRef.current * DT

        const edgeBaseX = width * (0.48 + sideRef.current * 0.04)

        for (let i = 1; i < NODE_COUNT - 1; i += 1) {
          let forcing = Math.sin(now * 0.0018 + i * 0.32) * 52

          if (pointerRef.current.active) {
            const ny = i * stepY
            const dy = Math.abs(pointerRef.current.y - ny)
            const dx = pointerRef.current.x - (edgeBaseX + nodes[i].x)
            if (dy < 85 && Math.abs(dx) < 95) {
              const influence = (1 - dy / 85) * (1 - Math.abs(dx) / 95)
              forcing += (pointerRef.current.vx * 18 - dx * 22) * influence
            }
          }

          relax(nodes[i], nodes[i - 1].x, nodes[i + 1].x, forcing)
        }

        nodes[0].x = nodes[1].x * 0.35
        nodes[NODE_COUNT - 1].x = nodes[NODE_COUNT - 2].x * 0.35
        accumulator -= DT
      }

      renderWave(width, height)
      rafId = window.requestAnimationFrame(loop)
    }

    if (!reducedMotion) {
      nodes[Math.floor(NODE_COUNT * 0.45)].v += 180
    }
    rafId = window.requestAnimationFrame(loop)

    return () => {
      if (card && !reducedMotion) {
        card.removeEventListener('pointermove', onPointerMove)
        card.removeEventListener('pointerleave', onPointerLeave)
      }
      if (rafId !== null) window.cancelAnimationFrame(rafId)
    }
  }, [reducedMotion])

  return (
    <svg
      ref={svgRef}
      className="hf-auth-liquid-svg"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="hfLimeGrad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#c8ff2e" />
          <stop offset="100%" stopColor="#a6f000" />
        </linearGradient>
        <radialGradient id="hfSphereGrad" cx="35%" cy="30%" r="70%">
          <stop offset="0%" stopColor="#e5ff85" />
          <stop offset="65%" stopColor="#a5e800" />
          <stop offset="100%" stopColor="#72a800" />
        </radialGradient>
        <clipPath id="hfWaveClip">
          <path ref={pathRef} d="" />
        </clipPath>
      </defs>

      <g clipPath="url(#hfWaveClip)">
        <rect width="100%" height="100%" fill="url(#hfLimeGrad)" />
        <g ref={sphereGroupRef}>
          <circle className="hf-liquid-sphere" cx="155" cy="435" r="95" fill="url(#hfSphereGrad)" />
          <circle className="hf-liquid-sphere" cx="65" cy="475" r="56" fill="url(#hfSphereGrad)" />
          <circle className="hf-liquid-sphere" cx="265" cy="470" r="48" fill="url(#hfSphereGrad)" />
        </g>
      </g>
    </svg>
  )
}