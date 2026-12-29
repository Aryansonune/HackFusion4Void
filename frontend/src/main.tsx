import { StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionConfig } from 'motion/react'
import './i18n/index.ts'
import './index.css'
import './components/ui/ui.css'
import App from './App.tsx'
import { AnimationLabPreview, Phase415Preview } from './preview/lazyPreview.ts'

const previewParam =
  typeof window !== 'undefined'
    ? new URLSearchParams(window.location.search).get('preview')
    : null

const isPreviewMode =
  typeof window !== 'undefined' &&
  (window.location.pathname === '/preview/phase-415' || previewParam === '4.15')

const isAnimationLab = previewParam === 'animation-lab'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isAnimationLab ? (
      <MotionConfig reducedMotion="user">
        <Suspense fallback={<div style={{ padding: '2rem' }}>Loading Animation Lab…</div>}>
          <AnimationLabPreview />
        </Suspense>
      </MotionConfig>
    ) : isPreviewMode ? (
      <Suspense fallback={<div style={{ padding: '2rem' }}>Loading Phase 4.15 Preview…</div>}>
        <Phase415Preview />
      </Suspense>
    ) : (
      <MotionConfig reducedMotion="user">
        <App />
      </MotionConfig>
    )}
  </StrictMode>,
)
