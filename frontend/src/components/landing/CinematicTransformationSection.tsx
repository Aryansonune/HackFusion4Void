import {
  motion,
  useMotionValueEvent,
  useReducedMotion,
  useScroll,
  useSpring,
} from 'motion/react'
import { Component, Suspense, lazy, useEffect, useRef, useState, type ReactNode } from 'react'
import afterNeighbourhoodUrl from '../../assets/landing/after-neighbourhood.jpg'
import beforeNeighbourhoodUrl from '../../assets/landing/before-neighbourhood.jpg'
import { CivicProblemAnnotations } from './CivicProblemAnnotations.tsx'

const GlassShatterCanvas = lazy(() => import('./GlassShatterCanvas.tsx'))

interface CanvasBoundaryProps {
  fallback: ReactNode
  children: ReactNode
}

class CanvasErrorBoundary extends Component<CanvasBoundaryProps, { hasError: boolean }> {
  state = { hasError: false }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback
    }
    return this.props.children
  }
}

type StoryStage = 'before' | 'shattering' | 'after'

export function CinematicTransformationSection() {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const prefersReducedMotion = Boolean(useReducedMotion())
  const [stage, setStage] = useState<StoryStage>('before')
  const [mobileView, setMobileView] = useState<'before' | 'after'>('before')
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(max-width: 720px)').matches
      : false,
  )

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(max-width: 720px)')
    const onChange = (e: MediaQueryListEvent) => setIsMobile(e.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])

  const { scrollYProgress } = useScroll({
    target: containerRef,
    offset: ['start start', 'end end'],
  })
  const smoothProgress = useSpring(scrollYProgress, {
    stiffness: 180,
    damping: 28,
    restDelta: 0.002,
  })

  useMotionValueEvent(smoothProgress, 'change', (latest) => {
    const next: StoryStage =
      latest < 0.16 ? 'before' : latest < 0.84 ? 'shattering' : 'after'
    setStage((prev) => (prev === next ? prev : next))
  })

  const staticFallback = (
    <>
      <img
        src={afterNeighbourhoodUrl}
        alt="Restored Indian neighbourhood after civic grievances are resolved"
        className="hf-scene-img"
      />
      <img
        src={beforeNeighbourhoodUrl}
        alt="Indian neighbourhood showing six reported civic concerns"
        className="hf-scene-img"
        style={{
          opacity: (isMobile ? mobileView === 'before' : stage !== 'after') ? 1 : 0,
          transition: prefersReducedMotion ? 'none' : 'opacity 280ms ease',
        }}
      />
    </>
  )

  const activeMode = isMobile ? mobileView : stage === 'after' ? 'after' : 'before'

  return (
    <section
      id="transformation-story"
      ref={containerRef}
      className="hf-story-wrapper"
      aria-label="Neighbourhood civic transformation story"
    >
      <div className="hf-story-sticky">
        <div className="hf-ed-container">
          <div className="hf-story-topbar">
            <div>
              <div className={`hf-story-stage-label ${activeMode}`}>
                {activeMode === 'before'
                  ? stage === 'shattering'
                    ? 'Transition · Fracture in Progress'
                    : 'Stage 01 · Reported Neighbourhood Concerns'
                  : 'Stage 02 · Resolved & Confirmed'}
              </div>
              <h2 className="hf-story-caption">
                {activeMode === 'before'
                  ? 'Six everyday civic issues documented in one street'
                  : 'Same street, restored and confirmed by the citizen'}
              </h2>
            </div>

            {isMobile ? (
              <div className="hf-ed-nav" role="group" aria-label="Switch before or after view">
                <button
                  type="button"
                  className={mobileView === 'before' ? 'hf-ed-cta-primary' : 'hf-ed-nav-link'}
                  style={{ minHeight: '36px', padding: '0.35rem 0.8rem', fontSize: '0.82rem' }}
                  onClick={() => setMobileView('before')}
                >
                  Before
                </button>
                <button
                  type="button"
                  className={mobileView === 'after' ? 'hf-ed-cta-primary' : 'hf-ed-nav-link'}
                  style={{ minHeight: '36px', padding: '0.35rem 0.8rem', fontSize: '0.82rem' }}
                  onClick={() => setMobileView('after')}
                >
                  After
                </button>
              </div>
            ) : (
              <div className="hf-story-progress-track" aria-hidden="true">
                <motion.div
                  className="hf-story-progress-fill"
                  style={{ scaleX: smoothProgress }}
                />
              </div>
            )}
          </div>

          <div className="hf-scene-frame">
            {isMobile || prefersReducedMotion ? (
              staticFallback
            ) : (
              <CanvasErrorBoundary fallback={staticFallback}>
                <Suspense fallback={staticFallback}>
                  <GlassShatterCanvas
                    beforeSrc={beforeNeighbourhoodUrl}
                    afterSrc={afterNeighbourhoodUrl}
                    progress={smoothProgress}
                    reducedMotion={prefersReducedMotion}
                  />
                </Suspense>
              </CanvasErrorBoundary>
            )}

            {!isMobile && (
              <>
                <CivicProblemAnnotations mode="before" visible={stage === 'before'} />
                <CivicProblemAnnotations mode="after" visible={stage === 'after'} />
              </>
            )}
          </div>

          {isMobile && (
            <CivicProblemAnnotations mode={mobileView} visible />
          )}
        </div>
      </div>
    </section>
  )
}
