import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'motion/react'

export interface TabItem<T extends string = string> {
  id: T
  label: ReactNode
  disabled?: boolean
}

export interface TabsProps<T extends string = string> {
  items: Array<TabItem<T>>
  value: T
  onChange: (next: T) => void
  ariaLabel: string
  className?: string
}

export function Tabs<T extends string = string>({
  items,
  value,
  onChange,
  ariaLabel,
  className = '',
}: TabsProps<T>) {
  const layoutGroupId = useId()
  const prefersReducedMotion = useReducedMotion()
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([])

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const enabledIndices = items
      .map((item, idx) => (item.disabled ? -1 : idx))
      .filter((idx) => idx !== -1)
    if (enabledIndices.length === 0) return

    const pos = enabledIndices.indexOf(index)
    let nextIndex: number | null = null

    if (event.key === 'ArrowRight') {
      nextIndex = enabledIndices[(pos + 1) % enabledIndices.length]
    } else if (event.key === 'ArrowLeft') {
      nextIndex = enabledIndices[(pos - 1 + enabledIndices.length) % enabledIndices.length]
    } else if (event.key === 'Home') {
      nextIndex = enabledIndices[0]
    } else if (event.key === 'End') {
      nextIndex = enabledIndices[enabledIndices.length - 1]
    }

    if (nextIndex !== null) {
      event.preventDefault()
      onChange(items[nextIndex].id)
      tabRefs.current[nextIndex]?.focus()
    }
  }

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={['hf-tabs', className].filter(Boolean).join(' ')}
    >
      {items.map((item, index) => {
        const selected = item.id === value
        return (
          <button
            key={item.id}
            ref={(el) => {
              tabRefs.current[index] = el
            }}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            disabled={item.disabled}
            className="hf-tab"
            onClick={() => onChange(item.id)}
            onKeyDown={(e) => handleKeyDown(e, index)}
          >
            {selected && (
              <motion.span
                layoutId={prefersReducedMotion ? undefined : `hf-tab-${layoutGroupId}`}
                className="hf-tab-indicator"
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              />
            )}
            <span className="hf-tab-label">{item.label}</span>
          </button>
        )
      })}
    </div>
  )
}
