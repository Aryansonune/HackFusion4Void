import { createContext, useContext } from 'react'

export type ToastTone = 'success' | 'error' | 'pending' | 'info'

export interface ToastItem {
  id: string
  title: string
  description?: string
  tone: ToastTone
}

export interface ToastContextValue {
  toasts: ToastItem[]
  pushToast: (toast: Omit<ToastItem, 'id'>, durationMs?: number) => string
  dismissToast: (id: string) => void
}

export const ToastContext = createContext<ToastContextValue | null>(null)

export function useToast() {
  const ctx = useContext(ToastContext)
  if (!ctx) {
    throw new Error('useToast must be used within a ToastProvider')
  }
  return ctx
}
