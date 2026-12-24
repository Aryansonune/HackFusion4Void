import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WorkflowHistoryResponse, WorkflowRun } from '../types/operations.ts'
import { WorkflowOrchestrationPanel } from './WorkflowOrchestrationPanel.tsx'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeWorkflowRun(overrides: Partial<WorkflowRun> = {}): WorkflowRun {
  return {
    workflow_run_id: 'wf-001',
    grievance_id: 'g-water-001',
    initiated_by_user_id: 'u-off-1',
    department_id: 'D002',
    is_sensitive: false,
    workflow_status: 'WAITING_FOR_REVIEW',
    current_stage: 'RECOMMENDATION',
    pending_human_approval: 'RECOMMENDATION_REVIEW',
    completed_stages: [
      'INITIALIZE',
      'TRIAGE',
      'DUPLICATE_DETECTION',
      'KNOWLEDGE_RETRIEVAL',
      'INVESTIGATION_CONTEXT',
      'RECOMMENDATION',
    ],
    warnings: [],
    failed_stage: null,
    retry_count: 0,
    error_code: null,
    safe_error_message: null,
    recommendation_id: 'rec-001',
    communication_id: null,
    state_snapshot: {
      triage_result: {
        suggested_department_id: 'D002',
        suggested_priority: 'P2',
      },
      retrieval_result: {
        retrieval_mode: 'hybrid',
        evidence_available: true,
        citation_count: 2,
      },
      recommendation_result: {
        recommendation_id: 'rec-001',
        review_status: 'DRAFT',
        human_approved: false,
      },
    },
    created_at: '2026-12-25T02:30:00Z',
    updated_at: '2026-12-25T02:31:00Z',
    completed_at: null,
    cancelled_at: null,
    grievance_resolved_by_workflow: false,
    ...overrides,
  }
}

function makeHistory(workflowStatus: WorkflowRun['workflow_status'] = 'WAITING_FOR_REVIEW'): WorkflowHistoryResponse {
  return {
    workflow_run_id: 'wf-001',
    grievance_id: 'g-water-001',
    workflow_status: workflowStatus,
    events: [
      {
        event_id: 'ev-1',
        workflow_run_id: 'wf-001',
        stage_name: 'INITIALIZE',
        stage_status: 'COMPLETED',
        actor_user_id: 'u-off-1',
        attempt_number: 1,
        summary: 'Validated grievance and constructed minimal authorized context.',
        error_code: null,
        metadata: {},
        correlation_id: 'corr-1',
        started_at: '2026-12-25T02:30:00Z',
        ended_at: '2026-12-25T02:30:01Z',
      },
    ],
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Phase 4.12 WorkflowOrchestrationPanel UI', () => {
  it('supports starting orchestration, waiting for review, resuming, and navigating to panels', async () => {
    let phase: 'empty' | 'waiting' | 'completed' = 'empty'

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url === '/api/v1/grievances/g-water-001/workflows' && method === 'GET') {
        if (phase === 'empty') return jsonResponse([])
        if (phase === 'waiting') return jsonResponse([makeWorkflowRun()])
        return jsonResponse([makeWorkflowRun({ workflow_status: 'COMPLETED', pending_human_approval: null })])
      }
      if (url === '/api/v1/grievances/g-water-001/workflow' && method === 'POST') {
        phase = 'waiting'
        return jsonResponse(makeWorkflowRun())
      }
      if (url === '/api/v1/workflows/wf-001/history' && method === 'GET') {
        return jsonResponse(makeHistory(phase === 'completed' ? 'COMPLETED' : 'WAITING_FOR_REVIEW'))
      }
      if (url === '/api/v1/workflows/wf-001/resume' && method === 'POST') {
        phase = 'completed'
        return jsonResponse(
          makeWorkflowRun({
            workflow_status: 'COMPLETED',
            current_stage: 'COMPLETION',
            pending_human_approval: null,
            completed_stages: [
              'INITIALIZE',
              'TRIAGE',
              'DUPLICATE_DETECTION',
              'KNOWLEDGE_RETRIEVAL',
              'INVESTIGATION_CONTEXT',
              'RECOMMENDATION',
              'COMMUNICATION_DRAFT',
              'COMPLETION',
            ],
          }),
        )
      }
      return jsonResponse({ detail: `Unexpected ${method} ${url}` }, 500)
    })

    const onOpenRecommendation = vi.fn()
    const onOpenCommunication = vi.fn()

    render(
      <WorkflowOrchestrationPanel
        token="test-token"
        role="OFFICER"
        caseSummary={{
          grievance_id: 'g-water-001',
          title: 'Water interruption',
          department_id: 'D002',
        }}
        onClose={() => {}}
        onOpenRecommendation={onOpenRecommendation}
        onOpenCommunication={onOpenCommunication}
      />,
    )

    expect(
      await screen.findByText(/No workflow orchestration runs recorded/i),
    ).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Start Orchestration' }))

    expect(await screen.findByText('WAITING_FOR_REVIEW')).toBeTruthy()
    expect(screen.getByText(/Human Review Required: RECOMMENDATION_REVIEW/i)).toBeTruthy()
    expect(screen.getByText(/2 citation\(s\)/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Open Recommendation Review' }))
    expect(onOpenRecommendation).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Open Communication Drafts' }))
    expect(onOpenCommunication).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Resume Workflow' }))
    await waitFor(() => {
      expect(screen.queryByText(/Human Review Required/i)).toBeNull()
    })
    expect(screen.getAllByText('COMPLETED').length).toBeGreaterThanOrEqual(8)
  })

  it('displays failure state and retry control', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url === '/api/v1/grievances/g-water-001/workflows') {
        return jsonResponse([
          makeWorkflowRun({
            workflow_status: 'FAILED',
            failed_stage: 'TRIAGE',
            error_code: 'STAGE_TIMEOUT',
            safe_error_message: 'Stage execution timed out.',
            pending_human_approval: null,
          }),
        ])
      }
      if (url === '/api/v1/workflows/wf-001/history') {
        return jsonResponse(makeHistory('FAILED'))
      }
      return jsonResponse({})
    })

    render(
      <WorkflowOrchestrationPanel
        token="test-token"
        role="ADMIN"
        caseSummary={{
          grievance_id: 'g-water-001',
          title: 'Water interruption',
          department_id: 'D002',
        }}
        onClose={() => {}}
        onOpenRecommendation={() => {}}
        onOpenCommunication={() => {}}
      />,
    )

    expect(await screen.findByText(/Failed at TRIAGE:/i)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Retry Workflow' })).toBeTruthy()
  })
})
