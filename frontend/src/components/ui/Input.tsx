import { forwardRef, useId, useState, type InputHTMLAttributes, type TextareaHTMLAttributes } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { AlertCircleIcon, EyeIcon, EyeOffIcon, SearchIcon } from './icons.tsx'

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string
  helperText?: string
  error?: string | null
  showPasswordToggle?: boolean
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    label,
    helperText,
    error,
    type = 'text',
    showPasswordToggle,
    required,
    id,
    className = '',
    ...props
  },
  ref,
) {
  const generatedId = useId()
  const inputId = id ?? generatedId
  const helperId = `${inputId}-helper`
  const errorId = `${inputId}-error`
  const prefersReducedMotion = useReducedMotion()

  const isPassword = type === 'password'
  const canTogglePassword = showPasswordToggle ?? isPassword
  const isSearch = type === 'search'
  const [passwordVisible, setPasswordVisible] = useState(false)

  const resolvedType = isPassword && passwordVisible ? 'text' : type
  const describedBy = [error ? errorId : null, helperText ? helperId : null]
    .filter(Boolean)
    .join(' ') || undefined

  const inputClasses = [
    'hf-input',
    isSearch ? 'hf-input--with-left-icon' : '',
    canTogglePassword ? 'hf-input--with-right-action' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ')

  return (
    <div className="hf-field">
      {label && (
        <label className="hf-label" htmlFor={inputId}>
          <span>{label}</span>
          {required && (
            <span className="hf-required-mark" aria-hidden="true">
              *
            </span>
          )}
        </label>
      )}
      <div className="hf-input-wrap">
        {isSearch && (
          <span className="hf-input-icon-left">
            <SearchIcon size={16} />
          </span>
        )}
        <input
          ref={ref}
          id={inputId}
          type={resolvedType}
          required={required}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={inputClasses}
          {...props}
        />
        {canTogglePassword && (
          <button
            type="button"
            className="hf-input-action-btn"
            onClick={() => setPasswordVisible((v) => !v)}
            aria-label={passwordVisible ? 'Hide input value' : 'Show input value'}
            aria-pressed={passwordVisible}
          >
            {passwordVisible ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
          </button>
        )}
      </div>
      {helperText && !error && (
        <p id={helperId} className="hf-helper-text">
          {helperText}
        </p>
      )}
      <AnimatePresence initial={false}>
        {error && (
          <motion.p
            id={errorId}
            className="hf-error-text"
            role="alert"
            initial={prefersReducedMotion ? false : { opacity: 0, y: -3 }}
            animate={{ opacity: 1, y: 0 }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, y: -2 }}
            transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
          >
            <AlertCircleIcon size={14} />
            <span>{error}</span>
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  )
})

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string
  helperText?: string
  error?: string | null
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, helperText, error, required, id, className = '', ...props },
  ref,
) {
  const generatedId = useId()
  const inputId = id ?? generatedId
  const helperId = `${inputId}-helper`
  const errorId = `${inputId}-error`
  const describedBy = [error ? errorId : null, helperText ? helperId : null]
    .filter(Boolean)
    .join(' ') || undefined

  return (
    <div className="hf-field">
      {label && (
        <label className="hf-label" htmlFor={inputId}>
          <span>{label}</span>
          {required && (
            <span className="hf-required-mark" aria-hidden="true">
              *
            </span>
          )}
        </label>
      )}
      <textarea
        ref={ref}
        id={inputId}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={['hf-textarea', className].filter(Boolean).join(' ')}
        {...props}
      />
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
