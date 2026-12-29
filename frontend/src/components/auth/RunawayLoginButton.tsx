import { motion, useMotionValue, useSpring, useTransform } from 'motion/react'
import { useCallback, useEffect, useRef, type MouseEvent, type PointerEvent as ReactPointerEvent } from 'react'

interface RunawayLoginButtonProps {
  isReady: boolean
  busy: boolean
  label: string
  loadingLabel: string
  reducedMotion: boolean
}

export function RunawayLoginButton({
  isReady,
  busy,
  label,
  loadingLabel,
  reducedMotion,
}: RunawayLoginButtonProps) {
  const arenaRef = useRef<HTMLDivElement | null>(null)
  const btnRef = useRef<HTMLButtonElement | null>(null)

  const targetX = useMotionValue(0)
  const targetY = useMotionValue(0)

  // Snappy spring so it darts away quickly
  const x = useSpring(targetX, { stiffness: 520, damping: 24, mass: 0.45 })
  const y = useSpring(targetY, { stiffness: 520, damping: 24, mass: 0.45 })
  const rotate = useTransform(x, [-160, 0, 160], [-10, 0, 10])

  const lineX2 = useTransform(x, (v) => `calc(50% + ${v.toFixed(2)}px)`)
  const lineY2 = useTransform(y, (v) => `calc(50% + ${v.toFixed(2)}px)`)
  const lineOpacity = useTransform([x, y], ([lx, ly]: number[]) =>
    Math.hypot(lx, ly) < 2 ? 0 : 0.65
  )

  const escapeFrom = useCallback((clientX: number, clientY: number) => {
    const arena = arenaRef.current
    const btn = btnRef.current
    if (!arena || !btn) return

    const arenaRect = arena.getBoundingClientRect()
    const hw = btn.offsetWidth / 2
    const hh = btn.offsetHeight / 2

    const maxX = Math.max(0, arenaRect.width / 2 - hw - 10)
    const maxY = Math.max(0, arenaRect.height / 2 - hh - 10)

    const homeX = arenaRect.left + arenaRect.width / 2
    const homeY = arenaRect.top + arenaRect.height / 2

    const curX = targetX.get()
    const curY = targetY.get()

    // Test all 4 corners + opposite edge and pick the spot farthest from the cursor
    const candidates = [
      { cx: -maxX, cy: -maxY },
      { cx: maxX, cy: -maxY },
      { cx: -maxX, cy: maxY },
      { cx: maxX, cy: maxY },
      { cx: curX >= 0 ? -maxX : maxX, cy: 0 },
    ]

    let best = candidates[0]
    let bestScore = -1

    for (const c of candidates) {
      const distFromCursor = Math.hypot(homeX + c.cx - clientX, homeY + c.cy - clientY)
      const distFromCurrent = Math.hypot(c.cx - curX, c.cy - curY)
      // Prefer spots far from cursor and different from current spot
      const score = distFromCursor + distFromCurrent * 0.25
      if (score > bestScore) {
        bestScore = score
        best = c
      }
    }

    targetX.set(best.cx)
    targetY.set(best.cy)
  }, [targetX, targetY])

  useEffect(() => {
    if (isReady || reducedMotion) {
      targetX.set(0)
      targetY.set(0)
      return
    }

    const handlePointerMove = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse' || busy) return
      const arena = arenaRef.current
      const btn = btnRef.current
      if (!arena || !btn || document.activeElement === btn) return

      const arenaRect = arena.getBoundingClientRect()
      const hw = btn.offsetWidth / 2
      const hh = btn.offsetHeight / 2

      const homeX = arenaRect.left + arenaRect.width / 2
      const homeY = arenaRect.top + arenaRect.height / 2

      const dx = homeX + targetX.get() - e.clientX
      const dy = homeY + targetY.get() - e.clientY

      const ex = Math.max(Math.abs(dx) - hw, 0)
      const ey = Math.max(Math.abs(dy) - hh, 0)
      const edgeDist = Math.hypot(ex, ey)

      // Larger trigger radius so it escapes before the cursor can touch it
      if (edgeDist < 58) {
        escapeFrom(e.clientX, e.clientY)
      }
    }

    const handlePointerLeave = () => {
      targetX.set(0)
      targetY.set(0)
    }

    window.addEventListener('pointermove', handlePointerMove)
    document.addEventListener('pointerleave', handlePointerLeave)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      document.removeEventListener('pointerleave', handlePointerLeave)
    }
  }, [isReady, busy, reducedMotion, targetX, targetY, escapeFrom])

  function handlePointerIntercept(e: ReactPointerEvent<HTMLButtonElement>) {
    if (isReady || busy || reducedMotion || e.pointerType !== 'mouse') return
    if (document.activeElement === btnRef.current) return
    e.preventDefault()
    escapeFrom(e.clientX, e.clientY)
  }

  function handleClick(e: MouseEvent<HTMLButtonElement>) {
    // detail === 0 means keyboard activation (Enter/Space), which stays allowed
    if (!isReady && !reducedMotion && e.detail > 0) {
      e.preventDefault()
      escapeFrom(e.clientX, e.clientY)
    }
  }

  return (
    <div>
      <div ref={arenaRef} className="hf-runaway-arena">
        <svg className="hf-runaway-tether-svg" aria-hidden="true">
          <circle cx="50%" cy="50%" r="4" fill="#123C2A" opacity="0.45" />
          <motion.line
            x1="50%"
            y1="50%"
            x2={lineX2}
            y2={lineY2}
            stroke="#123C2A"
            strokeWidth="2"
            strokeDasharray="4 4"
            style={{ opacity: lineOpacity }}
          />
        </svg>

        <span className="hf-runaway-socket" aria-hidden="true" />

        <motion.button
          ref={btnRef}
          type="submit"
          className={`hf-auth-submit-btn ${isReady ? 'ready' : ''}`}
          style={{ x, y, rotate }}
          disabled={busy}
          onPointerEnter={handlePointerIntercept}
          onPointerDown={handlePointerIntercept}
          onClick={handleClick}
        >
          {busy ? loadingLabel : label}
        </motion.button>
      </div>

      <p className="hf-runaway-hint" aria-live="polite">
        {isReady
          ? 'Credentials look ready — click to sign in.'
          : 'Enter a valid email and 8+ character password to lock the Sign In button.'}
      </p>
    </div>
  )
}