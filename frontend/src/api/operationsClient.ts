import { ApiClientError } from './intakeClient.ts'
import type {
  AdminAdjudicatePayload,
  AutomationHistoryResponse,
  AutomationProposal,
  AutomationTask,
  EditCommunicationDraftPayload,
  GenerateCommunicationPayload,
  GenerateRecommendationPayload,
  OfficerCommunication,
  OfficerCommunicationListResponse,
  OperationalGrievanceDetail,
  OperationalGrievanceListResponse,
  ResolutionRecommendation,
  ResolutionRecommendationListResponse,
  ReviewCommunicationPayload,
  ReviewRecommendationPayload,
  RuleEvaluationResponse,
  SlaAlertListResponse,
  SlaEscalationResponse,
  SubmitCommunicationReviewPayload,
  SubmitRecommendationReviewPayload,
  WorkflowHistoryResponse,
  WorkflowResumeAction,
  WorkflowRun,
} from '../types/operations.ts'

async function parseErrorDetail(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: unknown }
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail
    }
    if (Array.isArray(data?.detail)) {
      return data.detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            return String((item as { msg: unknown }).msg)
          }
          return JSON.stringify(item)
        })
        .join('; ')
    }
  } catch {
    // Ignore non-JSON error bodies safely
  }
  return `Request failed with status ${resp.status}.`
}

async function opsRequest<T>(
  url: string,
  options: { method?: string; token: string; body?: unknown },
): Promise<T> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${options.token}`,
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }
  const resp = await fetch(url, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })
  if (!resp.ok) {
    throw new ApiClientError(await parseErrorDetail(resp), resp.status)
  }
  return (await resp.json()) as T
}

export async function fetchSlaAlerts(token: string): Promise<SlaAlertListResponse> {
  return opsRequest<SlaAlertListResponse>('/api/v1/sla/alerts', { token })
}

export async function dispatchMockEscalation(
  token: string,
  grievanceId: string,
): Promise<SlaEscalationResponse> {
  return opsRequest<SlaEscalationResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/escalate`,
    { method: 'POST', token },
  )
}

export async function fetchDisputedGrievances(
  token: string,
  role: 'OFFICER' | 'ADMIN',
): Promise<OperationalGrievanceListResponse> {
  const base =
    role === 'ADMIN'
      ? '/api/v1/admin/grievances?status=DISPUTED'
      : '/api/v1/officer/grievances?status=DISPUTED'
  return opsRequest<OperationalGrievanceListResponse>(base, { token })
}

export async function fetchOperationalGrievanceDetail(
  token: string,
  role: 'OFFICER' | 'ADMIN',
  grievanceId: string,
): Promise<OperationalGrievanceDetail> {
  const base =
    role === 'ADMIN'
      ? `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}`
      : `/api/v1/officer/grievances/${encodeURIComponent(grievanceId)}`
  return opsRequest<OperationalGrievanceDetail>(base, { token })
}

export async function adjudicateDisputedGrievance(
  token: string,
  grievanceId: string,
  payload: AdminAdjudicatePayload,
): Promise<OperationalGrievanceDetail> {
  return opsRequest<OperationalGrievanceDetail>(
    `/api/v1/admin/grievances/${encodeURIComponent(grievanceId)}/adjudicate`,
    { method: 'POST', token, body: payload },
  )
}

export async function fetchGrievanceRecommendations(
  token: string,
  grievanceId: string,
): Promise<ResolutionRecommendationListResponse> {
  return opsRequest<ResolutionRecommendationListResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/recommendations`,
    { token },
  )
}

export async function fetchRecommendationDetail(
  token: string,
  recommendationId: string,
): Promise<ResolutionRecommendation> {
  return opsRequest<ResolutionRecommendation>(
    `/api/v1/recommendations/${encodeURIComponent(recommendationId)}`,
    { token },
  )
}

export async function generateGrievanceRecommendation(
  token: string,
  grievanceId: string,
  payload: GenerateRecommendationPayload = {},
): Promise<ResolutionRecommendation> {
  return opsRequest<ResolutionRecommendation>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/recommendations`,
    { method: 'POST', token, body: payload },
  )
}

export async function submitRecommendationForReview(
  token: string,
  recommendationId: string,
  payload: SubmitRecommendationReviewPayload = {},
): Promise<ResolutionRecommendation> {
  return opsRequest<ResolutionRecommendation>(
    `/api/v1/recommendations/${encodeURIComponent(recommendationId)}/submit`,
    { method: 'POST', token, body: payload },
  )
}

export async function reviewGrievanceRecommendation(
  token: string,
  recommendationId: string,
  payload: ReviewRecommendationPayload,
): Promise<ResolutionRecommendation> {
  return opsRequest<ResolutionRecommendation>(
    `/api/v1/recommendations/${encodeURIComponent(recommendationId)}/review`,
    { method: 'POST', token, body: payload },
  )
}

export async function fetchGrievanceCommunications(
  token: string,
  grievanceId: string,
): Promise<OfficerCommunicationListResponse> {
  return opsRequest<OfficerCommunicationListResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/communications`,
    { token },
  )
}

export async function generateGrievanceCommunication(
  token: string,
  grievanceId: string,
  payload: GenerateCommunicationPayload = {},
): Promise<OfficerCommunication> {
  return opsRequest<OfficerCommunication>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/communications`,
    { method: 'POST', token, body: payload },
  )
}

export async function editCommunicationDraft(
  token: string,
  communicationId: string,
  payload: EditCommunicationDraftPayload,
): Promise<OfficerCommunication> {
  return opsRequest<OfficerCommunication>(
    `/api/v1/communications/${encodeURIComponent(communicationId)}`,
    { method: 'PATCH', token, body: payload },
  )
}

export async function submitCommunicationForReview(
  token: string,
  communicationId: string,
  payload: SubmitCommunicationReviewPayload = {},
): Promise<OfficerCommunication> {
  return opsRequest<OfficerCommunication>(
    `/api/v1/communications/${encodeURIComponent(communicationId)}/submit`,
    { method: 'POST', token, body: payload },
  )
}

export async function reviewCommunication(
  token: string,
  communicationId: string,
  payload: ReviewCommunicationPayload,
): Promise<OfficerCommunication> {
  return opsRequest<OfficerCommunication>(
    `/api/v1/communications/${encodeURIComponent(communicationId)}/review`,
    { method: 'POST', token, body: payload },
  )
}

export async function sendApprovedCommunication(
  token: string,
  communicationId: string,
): Promise<OfficerCommunication> {
  return opsRequest<OfficerCommunication>(
    `/api/v1/communications/${encodeURIComponent(communicationId)}/send`,
    { method: 'POST', token },
  )
}

export async function fetchGrievanceWorkflows(
  token: string,
  grievanceId: string,
): Promise<WorkflowRun[]> {
  return opsRequest<WorkflowRun[]>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/workflows`,
    { token },
  )
}

export async function startGrievanceWorkflow(
  token: string,
  grievanceId: string,
  language: 'en' | 'hi' | 'mr' = 'en',
): Promise<WorkflowRun> {
  return opsRequest<WorkflowRun>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/workflow`,
    { method: 'POST', token, body: { language } },
  )
}

export async function fetchWorkflowStatus(
  token: string,
  workflowRunId: string,
): Promise<WorkflowRun> {
  return opsRequest<WorkflowRun>(
    `/api/v1/workflows/${encodeURIComponent(workflowRunId)}`,
    { token },
  )
}

export async function fetchWorkflowHistory(
  token: string,
  workflowRunId: string,
): Promise<WorkflowHistoryResponse> {
  return opsRequest<WorkflowHistoryResponse>(
    `/api/v1/workflows/${encodeURIComponent(workflowRunId)}/history`,
    { token },
  )
}

export async function resumeWorkflowRun(
  token: string,
  workflowRunId: string,
  action: WorkflowResumeAction,
  notes?: string,
): Promise<WorkflowRun> {
  return opsRequest<WorkflowRun>(
    `/api/v1/workflows/${encodeURIComponent(workflowRunId)}/resume`,
    { method: 'POST', token, body: { action, notes: notes || null } },
  )
}

export async function cancelWorkflowRun(
  token: string,
  workflowRunId: string,
  reason?: string,
): Promise<WorkflowRun> {
  return opsRequest<WorkflowRun>(
    `/api/v1/workflows/${encodeURIComponent(workflowRunId)}/cancel`,
    { method: 'POST', token, body: { reason: reason || null } },
  )
}

export async function evaluateGrievanceAutomation(
  token: string,
  grievanceId: string,
): Promise<RuleEvaluationResponse> {
  return opsRequest<RuleEvaluationResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/automation/evaluate`,
    { method: 'POST', token, body: { create_tasks: true, create_proposals: true } },
  )
}

export async function fetchAutomationTasks(
  token: string,
  grievanceId: string,
): Promise<AutomationTask[]> {
  return opsRequest<AutomationTask[]>(
    `/api/v1/automation/tasks?grievance_id=${encodeURIComponent(grievanceId)}`,
    { token },
  )
}

export async function fetchActionProposals(
  token: string,
  grievanceId: string,
): Promise<AutomationProposal[]> {
  return opsRequest<AutomationProposal[]>(
    `/api/v1/automation/proposals?grievance_id=${encodeURIComponent(grievanceId)}`,
    { token },
  )
}

export async function reviewActionProposal(
  token: string,
  proposalId: string,
  decision: 'APPROVED' | 'REJECTED',
  reviewComment?: string,
): Promise<AutomationProposal> {
  return opsRequest<AutomationProposal>(
    `/api/v1/automation/proposals/${encodeURIComponent(proposalId)}/review`,
    {
      method: 'POST',
      token,
      body: { decision, review_comment: reviewComment || null },
    },
  )
}

export async function executeApprovedProposal(
  token: string,
  proposalId: string,
): Promise<AutomationProposal> {
  return opsRequest<AutomationProposal>(
    `/api/v1/automation/proposals/${encodeURIComponent(proposalId)}/execute`,
    { method: 'POST', token },
  )
}

export async function fetchAutomationHistory(
  token: string,
  grievanceId: string,
): Promise<AutomationHistoryResponse> {
  return opsRequest<AutomationHistoryResponse>(
    `/api/v1/grievances/${encodeURIComponent(grievanceId)}/automation/history`,
    { token },
  )
}

export async function startEvaluationRun(
  token: string,
  payload: import('../types/operations').StartEvaluationPayload,
): Promise<import('../types/operations').EvaluationRunReport> {
  return opsRequest<import('../types/operations').EvaluationRunReport>(
    '/api/v1/evaluations/runs',
    { method: 'POST', token, body: payload },
  )
}

export async function fetchEvaluationRuns(
  token: string,
): Promise<import('../types/operations').EvaluationRunSummary[]> {
  return opsRequest<import('../types/operations').EvaluationRunSummary[]>(
    '/api/v1/evaluations/runs',
    { token },
  )
}

export async function fetchEvaluationReport(
  token: string,
  runId: string,
): Promise<import('../types/operations').EvaluationRunReport> {
  return opsRequest<import('../types/operations').EvaluationRunReport>(
    `/api/v1/evaluations/runs/${encodeURIComponent(runId)}`,
    { token },
  )
}

export async function fetchObservabilitySummary(
  token: string,
): Promise<import('../types/operations').ObservabilitySummaryResponse> {
  return opsRequest<import('../types/operations').ObservabilitySummaryResponse>(
    '/api/v1/observability/summary',
    { token },
  )
}
