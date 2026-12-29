import { useEffect, useId, useRef, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { Button } from './Button.tsx'
import { CloseIcon } from './icons.tsx'

export interface ModalProps {
  open: boolean
  title: string
  description?: string
  children?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  confirmVariant?: 'primary' | 'danger'
  confirmDisabled?: boolean
  busy?: boolean
  closeOnEscape?: boolean
  onConfirm?: () => void
  onClose: () => void
}

export function Modal({
  open,
  title,
  description,
  children,
  confirmLabel,
  cancelLabel = 'Cancel',
  confirmVariant = 'primary',
  confirmDisabled = false,
  busy = false,
  closeOnEscape = true,
  onConfirm,
  onClose,
}: ModalProps) {
  const titleId = useId()
  const descId = useId()
  const dialogRef = useRef<HTMLDivElement | null>(null)
  const previousFocusRef = useRef<HTMLElement | null>(null)
  const prefersReducedMotion = useReducedMotion()

  useEffect(() => {
    if (!open) return
    previousFocusRef.current = document.activeElement as HTMLElement | null
    const focusTimer = window.setTimeout(() => {
      dialogRef.current?.focus()
    }, 0)

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && closeOnEscape && !busy) {
        event.stopPropagation()
        onClose()
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => {
      window.clearTimeout(focusTimer)
      document.removeEventListener('keydown', handleKeyDown)
      previousFocusRef.current?.focus?.()
    }
  }, [open, closeOnEscape, busy, onClose])

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="hf-modal-backdrop"
          initial={prefersReducedMotion ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={prefersReducedMotion ? undefined : { opacity: 0 }}
          transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && closeOnEscape && !busy) {
              onClose()
            }
          }}
        >
          <motion.div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            aria-describedby={description ? descId : undefined}
            tabIndex={-1}
            className="hf-modal"
            initial={prefersReducedMotion ? false : { opacity: 0, scale: 0.98, y: 6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, scale: 0.98, y: 4 }}
            transition={{ duration: 0.21, ease: [0.22, 1, 0.36, 1] }}
          >
            <div className="hf-modal-header">
              <div>
                <h2 id={titleId} className="hf-modal-title">
                  {title}
                </h2>
                {description && (
                  <p id={descId} className="hf-helper-text" style={{ marginTop: '0.25rem' }}>
                    {description}
                  </p>
                )}
              </div>
              <button
                type="button"
                className="hf-toast-close"
                onClick={onClose}
                disabled={busy}
                aria-label="Close dialog"
              >
                <CloseIcon size={16} />
              </button>
            </div>

            {children && <div className="hf-modal-body">{children}</div>}

            <div className="hf-modal-footer">
              <Button variant="secondary" onClick={onClose} disabled={busy}>
                {cancelLabel}
              </Button>
              {onConfirm && confirmLabel && (
                <Button
                  variant={confirmVariant}
                  onClick={onConfirm}
                  disabled={confirmDisabled}
                  loading={busy}
                >
                  {confirmLabel}
                </Button>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
