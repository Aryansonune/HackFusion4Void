import { forwardRef, useEffect, useId, useRef, useState, type ReactNode, type SelectHTMLAttributes } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { AlertCircleIcon, CheckIcon, ChevronDownIcon } from './icons.tsx'

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string
  helperText?: string
  error?: string | null
  options?: SelectOption[]
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { label, helperText, error, options, required, id, className = '', children, ...props },
  ref,
) {
  const generatedId = useId()
  const selectId = id ?? generatedId
  const helperId = `${selectId}-helper`
  const errorId = `${selectId}-error`
  const describedBy = [error ? errorId : null, helperText ? helperId : null]
    .filter(Boolean)
    .join(' ') || undefined

  return (
    <div className="hf-field">
      {label && (
        <label className="hf-label" htmlFor={selectId}>
          <span>{label}</span>
          {required && (
            <span className="hf-required-mark" aria-hidden="true">
              *
            </span>
          )}
        </label>
      )}
      <div className="hf-select-wrap">
        <select
          ref={ref}
          id={selectId}
          required={required}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={['hf-select', className].filter(Boolean).join(' ')}
          {...props}
        >
          {options
            ? options.map((opt) => (
                <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                  {opt.label}
                </option>
              ))
            : children}
        </select>
        <span className="hf-select-chevron" aria-hidden="true">
          <ChevronDownIcon size={16} />
        </span>
      </div>
      {helperText && !error && (
        <p id={helperId} className="hf-helper-text">
          {helperText}
        </p>
      )}
      {error && (
        <p id={errorId} className="hf-error-text" role="alert">
          <AlertCircleIcon size={14} />
          <span>{error}</span>
        </p>
      )}
    </div>
  )
})

export interface DropdownMenuProps {
  triggerLabel: ReactNode
  items: SelectOption[]
  selectedValue?: string
  onSelect: (value: string) => void
  ariaLabel?: string
}

export function DropdownMenu({
  triggerLabel,
  items,
  selectedValue,
  onSelect,
  ariaLabel = 'Options menu',
}: DropdownMenuProps) {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const prefersReducedMotion = useReducedMotion()

  useEffect(() => {
    if (!open) return
    function handleOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleKey)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleKey)
    }
  }, [open])

  return (
    <div className="hf-dropdown" ref={containerRef}>
      <button
        type="button"
        className="hf-btn hf-btn--secondary"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span>{triggerLabel}</span>
        <ChevronDownIcon size={15} />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="listbox"
            className="hf-dropdown-menu"
            initial={prefersReducedMotion ? false : { opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, y: -4 }}
            transition={{ duration: 0.175, ease: [0.22, 1, 0.36, 1] }}
          >
            {items.map((item) => {
              const selected = item.value === selectedValue
              return (
                <button
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  disabled={item.disabled}
                  className="hf-dropdown-item"
                  onClick={() => {
                    onSelect(item.value)
                    setOpen(false)
                  }}
                >
                  <span>{item.label}</span>
                  {selected && <CheckIcon size={14} />}
                </button>
              )
            })}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
