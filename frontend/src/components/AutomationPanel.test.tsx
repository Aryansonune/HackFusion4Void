import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AutomationProposal, AutomationTask } from '../types/operations.ts'
import { AutomationPanel } from './AutomationPanel.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeTask(overrides: Partial<AutomationTask> = {}): AutomationTask {
  return {
    task_id: 'task-001',
    grievance_id: 'g-water-001',
    department_id: 'D002',
    assigned_officer_user_id: null,
    is_sensitive: false,
    task_type: 'ESCALATION_REVIEW',
    rule_id: 'RULE_SLA_BREACHED_ESCALATION',
    rule_version: 'v1',
    explanation: 'SLA risk is BREACHED. Human escalation review recommended.',
    priority: 'CRITICAL',
    status: 'OPEN',
    due_at: null,
    idempotency_key: 'task:RULE_SLA_BREACHED_ESCALATION:v1:g-water-001',
    created_by_user_id: 'u-off-1',
    created_at: '2026-12-25T03:30:00Z',
    updated_at: '2026-12-25T03:30:00Z',
    completed_at: null,
    ...overrides,
  }
}

function makeProposal(overrides: Partial<AutomationProposal> = {}): AutomationProposal {
  return {
    proposal_id: 'prop-001',
    grievance_id: 'g-water-001',
    department_id: 'D002',
    is_sensitive: false,
    action_type: 'RECOMMEND_ESCALATION',
    rule_id: 'RULE_SLA_BREACHED_ESCALATION',
    rule_version: 'v1',
    reason: 'SLA risk is BREACHED. Human escalation review recommended.',
    context: { sla_risk_level: 'BREACHED' },
    requires_approval: true,
    status: 'PROPOSED',
    idempotency_key: 'proposal:RULE_SLA_BREACHED_ESCALATION:v1:g-water-001',
    proposed_by_user_id: 'u-off-1',
    reviewed_by_user_id: null,
    review_comment: null,
    reviewed_at: null,
    executed_by_user_id: null,
    executed_at: null,
    execution_outcome: null,
    created_at: '2026-12-25T03:30:00Z',
    updated_at: '2026-12-25T03:30:00Z',
    ...overrides,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Phase 4.13 AutomationPanel UI', () => {
  it('evaluates rules, approves a proposal, and executes it', async () => {
    let phase: 'empty' | 'proposed' | 'approved' | 'executed' = 'empty'

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.includes('/api/v1/automation/tasks') && method === 'GET') {
        return jsonResponse(phase === 'empty' ? [] : [makeTask()])
      }
      if (url.includes('/api/v1/automation/proposals') && method === 'GET') {
        if (phase === 'empty') return jsonResponse([])
        if (phase === 'proposed') return jsonResponse([makeProposal()])
        if (phase === 'approved') return jsonResponse([makeProposal({ status: 'APPROVED' })])
        return jsonResponse([
          makeProposal({
            status: 'EXECUTED',
            execution_outcome: 'Executed RECOMMEND_ESCALATION safely; grievance status unchanged.',
          }),
        ])
      }
      if (url.includes('/automation/history') && method === 'GET') {
        return jsonResponse({ grievance_id: 'g-water-001', events: [] })
      }
      if (url.includes('/automation/evaluate') && method === 'POST') {
        phase = 'proposed'
        return jsonResponse({
          grievance_id: 'g-water-001',
          matched_rules: [{ rule_id: 'RULE_SLA_BREACHED_ESCALATION', rule_version: 'v1' }],
          tasks_created: 1,
          proposals_created: 1,
          tasks: [makeTask()],
          proposals: [makeProposal()],
        })
      }
      if (url.includes('/review') && method === 'POST') {
        phase = 'approved'
        return jsonResponse(makeProposal({ status: 'APPROVED' }))
      }
      if (url.includes('/execute') && method === 'POST') {
        phase = 'executed'
        return jsonResponse(
          makeProposal({
            status: 'EXECUTED',
            execution_outcome: 'Executed RECOMMEND_ESCALATION safely; grievance status unchanged.',
          }),
        )
      }
      return jsonResponse({ detail: `Unexpected ${method} ${url}` }, 500)
    })

    render(
      <AutomationPanel
        token="test-token"
        role="OFFICER"
        caseSummary={{
          grievance_id: 'g-water-001',
          title: 'Water disruption',
          department_id: 'D002',
        }}
        onClose={() => {}}
      />,
    )

    expect(await screen.findByText(/No automation tasks created yet/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Evaluate Rules' }))
    expect(await screen.findByText(/RECOMMEND_ESCALATION/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm APPROVED' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Execute Approved Action' }))
    const outcomes = await screen.findAllByText(
      /Executed RECOMMEND_ESCALATION safely; grievance status unchanged\./i,
    )
    expect(outcomes.length).toBeGreaterThanOrEqual(1)
  })

  it('requires a review comment when rejecting an action proposal', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/v1/automation/tasks')) return jsonResponse([makeTask()])
      if (url.includes('/api/v1/automation/proposals')) return jsonResponse([makeProposal()])
      if (url.includes('/automation/history')) return jsonResponse({ grievance_id: 'g-water-001', events: [] })
      return jsonResponse({})
    })

    render(
      <AutomationPanel
        token="test-token"
        role="ADMIN"
        caseSummary={{
          grievance_id: 'g-water-001',
          title: 'Water disruption',
          department_id: 'D002',
        }}
        onClose={() => {}}
      />,
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Reject' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm REJECTED' }))
    expect(
      await screen.findByText(/A review comment is required when rejecting an action proposal\./i),
    ).toBeTruthy()
  })

  it('renders API conflict error on execution failure without showing false success', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url.includes('/api/v1/automation/tasks')) return jsonResponse([makeTask()])
      if (url.includes('/api/v1/automation/proposals') && method === 'GET') {
        return jsonResponse([makeProposal({ status: 'APPROVED' })])
      }
      if (url.includes('/automation/history')) {
        return jsonResponse({ grievance_id: 'g-water-001', events: [] })
      }
      if (url.includes('/execute') && method === 'POST') {
        return jsonResponse(
          { detail: "Blocked: grievance is in terminal status 'CLOSED'." },
          409,
        )
      }
      return jsonResponse({})
    })

    render(
      <AutomationPanel
        token="test-token"
        role="OFFICER"
        caseSummary={{
          grievance_id: 'g-water-001',
          title: 'Water disruption',
          department_id: 'D002',
        }}
        onClose={() => {}}
      />,
    )

    fireEvent.click(await screen.findByRole('button', { name: 'Execute Approved Action' }))
    expect(
      await screen.findByText(/Blocked: grievance is in terminal status 'CLOSED'\./i),
    ).toBeTruthy()
    expect(screen.queryByText(/Executed RECOMMEND_ESCALATION safely/i)).toBeNull()
  })
})
