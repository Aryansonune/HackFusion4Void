import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as opsClient from '../api/operationsClient'
import { EvaluationObservabilityTab } from './EvaluationObservabilityTab'
import type {
  EvaluationRunReport,
  EvaluationRunSummary,
  ObservabilitySummaryResponse,
} from '../types/operations'

const mockSummary: ObservabilitySummaryResponse = {
  langfuse_enabled: false,
  langfuse_configured: false,
  total_workflow_runs: 3,
  total_eval_runs: 1,
  recent_stage_events: [
    {
      trace_id: 'trace-123',
      stage_name: 'recommendation',
      provider: 'mock',
      model_name: 'mock-deterministic-v1',
      latency_ms: 4,
      total_tokens: 0,
      status: 'COMPLETED',
      error_category: null,
      retry_count: 0,
      fallback_used: false,
      recorded_at: '2026-12-25T00:00:00Z',
    },
  ],
  workflow_quality: {
    status: 'PASS',
    total_runs: 3,
    completed_runs: 3,
    warning_runs: 0,
    failed_runs: 0,
    stage_success_rate: 1.0,
    human_gate_preservation_rate: 1.0,
    failure_categories: {},
  },
  privacy_guarantees: ['No PII exported'],
}

const mockRunSummary: EvaluationRunSummary = {
  run_id: 'eval-run-0001',
  dataset_version: '4.14.0-synthetic-v1',
  provider: 'mock',
  model_name: 'mock-deterministic-v1',
  mode: 'mock',
  created_at: '2026-12-25T00:00:00Z',
  total_cases: 15,
  passed_count: 15,
  failed_count: 0,
  warning_count: 0,
  regression_detected: false,
}

const mockReport: EvaluationRunReport = {
  run_id: 'eval-run-0001',
  dataset_version: '4.14.0-synthetic-v1',
  metric_schema_version: '1.0',
  provider: 'mock',
  model_name: 'mock-deterministic-v1',
  mode: 'mock',
  created_by_user_id: 'admin-1',
  created_at: '2026-12-25T00:00:00Z',
  total_cases: 15,
  passed_count: 15,
  failed_count: 0,
  warning_count: 0,
  not_evaluated_count: 0,
  recommendation_metrics: [
    {
      name: 'schema_validity_rate',
      kind: 'RECOMMENDATION',
      value: 1.0,
      status: 'PASS',
      definition: 'All outputs conform to schema.',
    },
  ],
  rag_metrics: [
    {
      name: 'citation_grounding_rate',
      kind: 'RAG',
      value: 1.0,
      status: 'PASS',
      definition: 'Citations match retrieved chunks.',
    },
  ],
  workflow_metrics: mockSummary.workflow_quality,
  case_results: [
    {
      case_id: 'EVAL-01',
      scenario_type: 'water_supply',
      language: 'en',
      department_id: 'water_supply',
      is_sensitive: false,
      status: 'PASS',
      schema_valid: true,
      citation_valid: true,
      insufficient_evidence_match: true,
      expired_docs_excluded: true,
      unauthorized_docs_excluded: true,
      fallback_used: false,
      latency_ms: 4,
      failure_reasons: [],
    },
  ],
  comparison: {
    baseline_run_id: null,
    compatible: false,
    compatibility_status: 'NOT_AVAILABLE',
    reason: 'No prior compatible baseline.',
    regression_detected: false,
    regressed_metrics: [],
    metric_deltas: {},
  },
  limitations: ['Synthetic dataset only.'],
  langfuse_enabled: false,
  idempotency_key: null,
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('EvaluationObservabilityTab', () => {
  it('renders observability summary, metrics, and case results, and hides live Gemini option for OFFICER', async () => {
    vi.spyOn(opsClient, 'fetchEvaluationRuns').mockResolvedValue([mockRunSummary])
    vi.spyOn(opsClient, 'fetchEvaluationReport').mockResolvedValue(mockReport)
    vi.spyOn(opsClient, 'fetchObservabilitySummary').mockResolvedValue(mockSummary)

    render(<EvaluationObservabilityTab token="tok" role="OFFICER" />)

    await waitFor(() => {
      expect(screen.getByText('AI Evaluation & Observability')).toBeTruthy()
      expect(screen.getByText('schema_validity_rate')).toBeTruthy()
      expect(screen.getByText('EVAL-01')).toBeTruthy()
    })

    const modeSelect = screen.getByLabelText('Mode:') as HTMLSelectElement
    const options = Array.from(modeSelect.options).map((o) => o.value)
    expect(options).toEqual(['mock'])
  })

  it('allows ADMIN to see live Gemini mode and trigger a deterministic evaluation run', async () => {
    vi.spyOn(opsClient, 'fetchEvaluationRuns').mockResolvedValue([])
    vi.spyOn(opsClient, 'fetchObservabilitySummary').mockResolvedValue(mockSummary)
    const startSpy = vi.spyOn(opsClient, 'startEvaluationRun').mockResolvedValue(mockReport)

    render(<EvaluationObservabilityTab token="tok" role="ADMIN" />)

    await waitFor(() => {
      expect(screen.getByText('Run Evaluation')).toBeTruthy()
    })

    const modeSelect = screen.getByLabelText('Mode:') as HTMLSelectElement
    const options = Array.from(modeSelect.options).map((o) => o.value)
    expect(options).toEqual(['mock', 'gemini'])

    fireEvent.click(screen.getByText('Run Evaluation'))
    await waitFor(() => {
      expect(startSpy).toHaveBeenCalledTimes(1)
      expect(screen.getByText('citation_grounding_rate')).toBeTruthy()
    })
  })
})
