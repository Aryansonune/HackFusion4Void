import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LandingPage } from './LandingPage.tsx'

describe('Landing Page + Interactive Transformation Preview', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders header, hero headline, transformation tabs, and portal navigation', () => {
    const onSelectRole = vi.fn()
    render(<LandingPage onSelectRole={onSelectRole} />)

    expect(screen.getAllByText('HackFusion 4.0').length).toBeGreaterThan(0)
    expect(
      screen.getByRole('heading', { name: /Your voice\. Our responsibility\./i }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('tablist', { name: /Complaint transformation preview/i }),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Resolved' }))
    expect(screen.getByText(/Road patched & cleared in 3 days/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Register \/ Sign in via Portal/i }))
    expect(onSelectRole).toHaveBeenCalledTimes(1)
  })
})
