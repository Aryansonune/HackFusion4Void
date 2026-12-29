import { useId, useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { InfoIcon } from './icons.tsx'

export interface TooltipProps {
  content: string
  label?: string
  children?: ReactNode
}

export function Tooltip({ content, label = 'More information', children }: TooltipProps) {
  const [visible, setVisible] = useState(false)
  const tooltipId = useId()
  const prefersReducedMotion = useReducedMotion()

  return (
    <span
      className="hf-tooltip-wrap"
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
    >
      <button
        type="button"
        className="hf-tooltip-trigger"
        aria-label={label}
        aria-describedby={visible ? tooltipId : undefined}
        onFocus={() => setVisible(true)}
        onBlur={() => setVisible(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            setVisible(false)
          }
        }}
      >
        {children ?? <InfoIcon size={14} />}
      </button>
      <AnimatePresence>
        {visible && (
          <motion.span
            id={tooltipId}
            role="tooltip"
            className="hf-tooltip-content"
            initial={prefersReducedMotion ? false : { opacity: 0, y: 3 }}
            animate={{ opacity: 1, y: 0 }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, y: 2 }}
            transition={{ duration: 0.15, ease: [0.22, 1, 0.36, 1] }}
          >
            {content}
          </motion.span>
        )}
      </AnimatePresence>
    </span>
  )
}
