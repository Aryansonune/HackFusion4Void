import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { AlertCircleIcon, CheckIcon, CloseIcon, InfoIcon, XCircleIcon } from './icons.tsx'
import { ToastContext, type ToastItem } from './toastContext.ts'

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const prefersReducedMotion = useReducedMotion()

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id))
  }, [])

  const pushToast = useCallback(
    (toast: Omit<ToastItem, 'id'>, durationMs = 5000) => {
      const id = `toast-${Date.now()}-${Math.random().toString(16).slice(2, 7)}`
      setToasts((prev) => [...prev, { ...toast, id }])
      if (durationMs > 0) {
        window.setTimeout(() => {
          dismissToast(id)
        }, durationMs)
      }
      return id
    },
    [dismissToast],
  )

  const value = useMemo(
    () => ({ toasts, pushToast, dismissToast }),
    [toasts, pushToast, dismissToast],
  )

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="hf-toast-region" aria-live="polite" aria-label="Notifications">
        <AnimatePresence initial={false}>
          {toasts.map((toast) => {
            const Icon =
              toast.tone === 'success'
                ? CheckIcon
                : toast.tone === 'error'
                  ? XCircleIcon
                  : toast.tone === 'pending'
                    ? AlertCircleIcon
                    : InfoIcon

            return (
              <motion.div
                key={toast.id}
                role={toast.tone === 'error' ? 'alert' : 'status'}
                className={`hf-toast hf-toast--${toast.tone}`}
                initial={prefersReducedMotion ? false : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={prefersReducedMotion ? undefined : { opacity: 0, y: 6 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              >
                <span style={{ marginTop: '0.1rem', display: 'inline-flex' }}>
                  <Icon size={16} />
                </span>
                <div className="hf-toast-body">
                  <p className="hf-toast-title">{toast.title}</p>
                  {toast.description && <p className="hf-toast-desc">{toast.description}</p>}
                </div>
                <button
                  type="button"
                  className="hf-toast-close"
                  onClick={() => dismissToast(toast.id)}
                  aria-label="Dismiss notification"
                >
                  <CloseIcon size={14} />
                </button>
              </motion.div>
            )
          })}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  )
}
