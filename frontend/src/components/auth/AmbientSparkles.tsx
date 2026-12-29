import { useEffect, useRef } from 'react'

interface AmbientSparklesProps {
  reducedMotion: boolean
}

interface Sparkle {
  x: number
  y: number
  r: number
  vy: number
  vx: number
  phase: number
  speed: number
  isLime: boolean
}

export function AmbientSparkles({ reducedMotion }: AmbientSparklesProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    let rafId: number | null = null
    let width = 0
    let height = 0

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = window.innerWidth
      height = window.innerHeight
      canvas.width = Math.floor(width * dpr)
      canvas.height = Math.floor(height * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }

    resize()
    window.addEventListener('resize', resize)

    // Sparse, calm particles (not heavy continuous snow)
    const COUNT = 28
    const sparkles: Sparkle[] = Array.from({ length: COUNT }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      r: 1.5 + Math.random() * 2.8,
      vy: 0.12 + Math.random() * 0.22, // very slow downward drift
      vx: (Math.random() - 0.5) * 0.14,
      phase: Math.random() * Math.PI * 2,
      speed: 0.008 + Math.random() * 0.012,
      isLime: Math.random() > 0.45,
    }))

    const draw = () => {
      ctx.clearRect(0, 0, width, height)

      for (const s of sparkles) {
        if (!reducedMotion) {
          s.y += s.vy
          s.x += s.vx + Math.sin(s.phase) * 0.08
          s.phase += s.speed

          if (s.y > height + 10) {
            s.y = -10
            s.x = Math.random() * width
          }
          if (s.x > width + 10) s.x = -10
          if (s.x < -10) s.x = width + 10
        }

        // Gentle fade in & out so they appear softly here and there
        const pulse = (Math.sin(s.phase) + 1) / 2
        const alpha = 0.14 + pulse * 0.52

        ctx.beginPath()
        ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2)
        if (s.isLime) {
          ctx.fillStyle = `rgba(182, 238, 60, ${alpha.toFixed(3)})`
        } else {
          ctx.fillStyle = `rgba(255, 255, 255, ${(alpha + 0.12).toFixed(3)})`
        }
        ctx.shadowColor = s.isLime ? 'rgba(182, 238, 60, 0.55)' : 'rgba(255, 255, 255, 0.8)'
        ctx.shadowBlur = 8
        ctx.fill()
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(draw)
      }
    }

    draw()

    return () => {
      window.removeEventListener('resize', resize)
      if (rafId !== null) window.cancelAnimationFrame(rafId)
    }
  }, [reducedMotion])

  return <canvas ref={canvasRef} className="hf-auth-sparkles-canvas" aria-hidden="true" />
}
