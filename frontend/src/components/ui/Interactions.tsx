import { useId, useState, type ChangeEvent, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { Button } from './Button.tsx'
import { CheckIcon, ChevronDownIcon, CloseIcon, CopyIcon, UploadIcon } from './icons.tsx'

export interface CopyButtonProps {
  value: string
  label?: string
  copiedLabel?: string
  onCopied?: () => void
}

export function CopyButton({
  value,
  label = 'Copy',
  copiedLabel = 'Copied',
  onCopied,
}: CopyButtonProps) {
  const [copied, setCopied] = useState(false)

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      onCopied?.()
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard API unavailable in restricted contexts; fail quietly without fake feedback
    }
  }

  return (
    <Button
      variant="secondary"
      size="sm"
      onClick={() => void handleCopy()}
      leftIcon={copied ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
      aria-live="polite"
    >
      {copied ? copiedLabel : label}
    </Button>
  )
}

export interface CollapsibleSectionProps {
  title: ReactNode
  defaultOpen?: boolean
  children: ReactNode
}

export function CollapsibleSection({
  title,
  defaultOpen = false,
  children,
}: CollapsibleSectionProps) {
  const [open, setOpen] = useState(defaultOpen)
  const panelId = useId()
  const prefersReducedMotion = useReducedMotion()

  return (
    <div className="hf-collapsible">
      <button
        type="button"
        className="hf-collapsible-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span>{title}</span>
        <motion.span
          animate={{ rotate: open ? 180 : 0 }}
          transition={prefersReducedMotion ? { duration: 0 } : { duration: 0.16 }}
          style={{ display: 'inline-flex' }}
        >
          <ChevronDownIcon size={16} />
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            id={panelId}
            className="hf-collapsible-panel"
            initial={prefersReducedMotion ? false : { opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, height: 0 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            style={{ overflow: 'hidden' }}
          >
            <div style={{ paddingTop: '0.65rem' }}>{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

export interface FileUploadFieldProps {
  label: string
  accept?: string
  helperText?: string
  file: File | null
  onFileChange: (file: File | null) => void
  disabled?: boolean
}

export function FileUploadField({
  label,
  accept,
  helperText,
  file,
  onFileChange,
  disabled = false,
}: FileUploadFieldProps) {
  const inputId = useId()

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const nextFile = event.target.files?.[0] ?? null
    onFileChange(nextFile)
    event.target.value = ''
  }

  return (
    <div className="hf-field">
      <span className="hf-label">{label}</span>
      {!file ? (
        <label htmlFor={inputId} className="hf-upload-drop">
          <UploadIcon size={18} />
          <span style={{ fontWeight: 500, fontSize: '0.88rem' }}>Choose file to attach</span>
          {helperText && <span className="hf-helper-text">{helperText}</span>}
          <input
            id={inputId}
            type="file"
            accept={accept}
            disabled={disabled}
            onChange={handleChange}
            style={{ position: 'absolute', width: '1px', height: '1px', opacity: 0, overflow: 'hidden' }}
          />
        </label>
      ) : (
        <div className="hf-upload-preview">
          <div>
            <strong>{file.name}</strong>{' '}
            <span className="hf-helper-text">
              ({Math.max(1, Math.round(file.size / 1024))} KB)
            </span>
          </div>
          <Button
            variant="text"
            size="sm"
            onClick={() => onFileChange(null)}
            aria-label={`Remove ${file.name}`}
            leftIcon={<CloseIcon size={14} />}
          >
            Remove
          </Button>
        </div>
      )}
    </div>
  )
}
