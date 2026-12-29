import { Suspense, type ReactNode } from 'react'
import { useReducedMotion } from 'motion/react'

export interface HeroVisualBoundaryProps {
  /** Static accessible fallback rendered on reduced-motion, mobile, or low-performance devices */
  fallback: ReactNode
  /** Optional lazy-loaded 3D scene slot (reserved for Phase 4.15.5) */
  interactiveScene?: ReactNode
  /** Explicitly force static fallback (e.g., low-power or mobile mode) */
  forceStatic?: boolean
  label?: string
  className?: string
}

/**
 * Isolated hero visual container for Phase 4.15.5 3D landing preparation.
 * Prevents future 3D canvas content from affecting page layout or navigation,
 * and falls back cleanly for reduced-motion and low-performance environments.
 */
export function HeroVisualBoundary({
  fallback,
  interactiveScene,
  forceStatic = false,
  label = 'Civic neighbourhood grievance lifecycle illustration',
  className = '',
}: HeroVisualBoundaryProps) {
  const prefersReducedMotion = useReducedMotion()
  const useStatic = forceStatic || Boolean(prefersReducedMotion) || !interactiveScene

  return (
    <div
      className={['hf-hero-boundary', className].filter(Boolean).join(' ')}
      role="region"
      aria-label={label}
      data-visual-mode={useStatic ? 'static' : 'interactive'}
    >
      {useStatic ? (
        fallback
      ) : (
        <Suspense fallback={fallback}>{interactiveScene}</Suspense>
      )}
    </div>
  )
}
