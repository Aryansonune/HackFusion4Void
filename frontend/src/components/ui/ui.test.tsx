import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  Button,
  CollapsibleSection,
  CopyButton,
  EmptyState,
  ErrorState,
  HeroVisualBoundary,
  Input,
  Modal,
  Select,
  Skeleton,
  StatusIndicator,
  Tabs,
  ToastProvider,
  Tooltip,
  useToast,
} from './index.ts'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function ToastHarness() {
  const { pushToast } = useToast()
  return (
    <Button onClick={() => pushToast({ title: 'Saved', tone: 'success' })}>
      Trigger Toast
    </Button>
  )
}

describe('Phase 4.15.1 Reusable UI Foundation', () => {
  it('Button prevents duplicate clicks while loading and supports variants', () => {
    const onClick = vi.fn()
    const { rerender } = render(
      <Button variant="primary" loading onClick={onClick}>
        Submit
      </Button>,
    )
    const btn = screen.getByRole('button', { name: 'Submit' })
    expect(btn).toBeDisabled()
    expect(btn).toHaveAttribute('aria-busy', 'true')
    fireEvent.click(btn)
    expect(onClick).not.toHaveBeenCalled()

    rerender(
      <Button variant="outline" onClick={onClick}>
        Submit
      </Button>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }))
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('Input supports password visibility toggle and accessible error state', () => {
    render(
      <Input
        label="Password"
        type="password"
        defaultValue="Secret#123"
        error="Minimum 8 characters"
      />,
    )
    const input = screen.getByLabelText('Password') as HTMLInputElement
    expect(input.type).toBe('password')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Minimum 8 characters')

    fireEvent.click(screen.getByRole('button', { name: 'Show input value' }))
    expect(input.type).toBe('text')
    fireEvent.click(screen.getByRole('button', { name: 'Hide input value' }))
    expect(input.type).toBe('password')
  })

  it('Select, StatusIndicator, EmptyState, ErrorState, Skeleton, and Tooltip render accessibly', () => {
    const onRetry = vi.fn()
    render(
      <div>
        <Select
          label="Department"
          options={[
            { value: 'D002', label: 'Water Supply' },
            { value: 'D001', label: 'Roads', disabled: true },
          ]}
          defaultValue="D002"
        />
        <StatusIndicator status="RESOLVED" />
        <StatusIndicator status="PENDING" />
        <EmptyState title="No items" description="Nothing to show." />
        <ErrorState title="Failed" message="Network error." onRetry={onRetry} />
        <Skeleton width="120px" height="16px" />
        <Tooltip content="Helpful note">
          <span>Help</span>
        </Tooltip>
      </div>,
    )

    expect(screen.getByLabelText('Department')).toHaveValue('D002')
    expect(screen.getByText('Resolved')).toBeInTheDocument()
    expect(screen.getByText('Pending')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('Tabs supports keyboard ArrowRight navigation and onChange', () => {
    const onChange = vi.fn()
    render(
      <Tabs
        ariaLabel="Views"
        value="a"
        onChange={onChange}
        items={[
          { id: 'a', label: 'First' },
          { id: 'b', label: 'Second' },
        ]}
      />,
    )
    const first = screen.getByRole('tab', { name: 'First' })
    fireEvent.keyDown(first, { key: 'ArrowRight' })
    expect(onChange).toHaveBeenCalledWith('b')
  })

  it('Modal handles Escape and confirm, ToastProvider displays and dismisses notifications', async () => {
    const onClose = vi.fn()
    const onConfirm = vi.fn()
    render(
      <ToastProvider>
        <ToastHarness />
        <Modal
          open
          title="Confirm Action"
          confirmLabel="Confirm"
          onConfirm={onConfirm}
          onClose={onClose}
        >
          <p>Proceed with action?</p>
        </Modal>
      </ToastProvider>,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Trigger Toast' }))
    expect(screen.getByText('Saved')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }))
    await waitFor(() => {
      expect(screen.queryByText('Saved')).not.toBeInTheDocument()
    })
  })

  it('CopyButton, CollapsibleSection, and HeroVisualBoundary work as expected', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })

    render(
      <div>
        <CopyButton value="#HG-2026-041" />
        <CollapsibleSection title="Details">
          <p>Hidden details</p>
        </CollapsibleSection>
        <HeroVisualBoundary
          forceStatic
          fallback={<div>Static Civic Street</div>}
          interactiveScene={<div>3D Scene</div>}
        />
      </div>,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Copy' }))
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('#HG-2026-041')
    })

    fireEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(screen.getByText('Hidden details')).toBeInTheDocument()

    expect(screen.getByText('Static Civic Street')).toBeInTheDocument()
    expect(screen.queryByText('3D Scene')).not.toBeInTheDocument()
  })
})
