import { fetchWithAuthRefresh } from './authSession.ts'

const API_BASE = ''

export interface CandidateBreakdown {
  workload_score: number
  priority_score: number
  sla_score: number
  expertise_score: number
  jurisdiction_score: number
  designation_bonus: number
}

export interface EligibleCandidate {
  user_id: string
  full_name: string
  email: string
  active_count: number
  high_priority_count: number
  sla_risk_count: number
  is_designated_duty_officer: boolean
  can_handle_sensitive: boolean
  total_score: number
  breakdown: CandidateBreakdown
}

export interface IneligibleCandidate {
  user_id: string
  full_name: string
  email: string
  reasons: string[]
}

export interface PipelineTraceStep {
  stage: string
  status: string
  duration_ms: number
  detail: string
}

export interface AssignmentDecisionItem {
  decision_id: string
  grievance_id: string
  actor_type: string
  model_or_provider: string
  classification_confidence: number
  original_category_id: string
  recommended_category_id: string
  final_department_id: string
  secondary_department_id: string | null
  policy_decision: string
  selected_officer_user_id: string | null
  selected_score: number | null
  eligible_candidates: EligibleCandidate[]
  ineligible_candidates: IneligibleCandidate[]
  explanation: string
  execution_result: string
  failure_reason: string | null
  pipeline_trace: PipelineTraceStep[]
  created_at: string
}

export interface CrossDepartmentTaskItem {
  subtask_id: string
  grievance_id: string
  primary_department_id: string
  secondary_department_id: string
  secondary_category_id: string | null
  issue_summary: string
  status: string
  assigned_officer_user_id: string | null
  created_by_actor: string
  created_at: string
  updated_at: string
}

export interface AssignmentExceptionItem {
  exception_id: string
  grievance_id: string
  department_id: string
  reason_code: string
  reason_detail: string
  status: string
  retry_count: number
  created_at: string
  updated_at: string
}

export interface WardRadarResponse {
  hotspots: Array<{
    taluka: string
    locality: string
    total_count: number
    active_count: number
    high_critical_count: number
    departments: string[]
    is_hotspot: boolean
  }>
  department_bottlenecks: Array<{
    department_id: string
    department_name: string
    total_grievances: number
    unassigned_count: number
    sla_risk_count: number
    active_officer_count: number
  }>
  officer_workloads: Array<{
    user_id: string
    full_name: string
    department_id: string | null
    department_name: string
    is_available: boolean
    can_handle_sensitive: boolean
    is_designated_duty_officer: boolean
    active_count: number
    high_priority_count: number
    sla_risk_count: number
  }>
}

export interface RoutingConfigItem {
  auto_assignment_enabled: boolean
  weight_workload: number
  weight_priority_load: number
  weight_sla_risk: number
  weight_expertise: number
  weight_jurisdiction: number
  designation_bonus: number
}

export interface SystemNotificationItem {
  notification_id: string
  grievance_id: string | null
  notification_type: string
  title: string
  message: string
  metadata: Record<string, unknown>
  is_read: boolean
  created_at: string
}

async function req<T>(path: string, token: string, init?: RequestInit): Promise<T> {
  const res = await fetchWithAuthRefresh(
    `${API_BASE}${path}`,
    {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    },
    token,
  )
  const text = await res.text()
  const data = text ? (JSON.parse(text) as T & { detail?: string }) : ({} as T)
  if (!res.ok) {
    throw new Error((data as { detail?: string })?.detail || `Request failed (${res.status})`)
  }
  return data
}

export async function fetchGrievanceRoutingDecision(
  token: string,
  grievanceId: string,
): Promise<{ decision: AssignmentDecisionItem | null; cross_department_tasks: CrossDepartmentTaskItem[] }> {
  return req(`/api/v1/routing/decisions/${encodeURIComponent(grievanceId)}`, token)
}

export async function simulateAutonomousRouting(
  token: string,
  grievanceId: string,
): Promise<{ decision: AssignmentDecisionItem }> {
  return req(`/api/v1/routing/simulate/${encodeURIComponent(grievanceId)}`, token, { method: 'POST' })
}

export async function fetchWardRadar(token: string): Promise<WardRadarResponse> {
  const raw = await req<Partial<WardRadarResponse> | null>('/api/v1/routing/radar', token)
  return {
    hotspots: Array.isArray(raw?.hotspots) ? raw.hotspots : [],
    department_bottlenecks: Array.isArray(raw?.department_bottlenecks)
      ? raw.department_bottlenecks
      : [],
    officer_workloads: Array.isArray(raw?.officer_workloads) ? raw.officer_workloads : [],
  }
}

export async function fetchAssignmentExceptions(
  token: string,
  status = 'OPEN',
): Promise<{ items: AssignmentExceptionItem[]; total: number }> {
  const raw = await req<{ items?: AssignmentExceptionItem[] | null; total?: number } | null>(
    `/api/v1/routing/exceptions?status=${encodeURIComponent(status)}`,
    token,
  )
  const items = Array.isArray(raw?.items) ? raw.items : []
  return {
    items,
    total: typeof raw?.total === 'number' ? raw.total : items.length,
  }
}

export async function retryAssignmentException(
  token: string,
  exceptionId: string,
): Promise<{ decision: AssignmentDecisionItem }> {
  return req(`/api/v1/routing/exceptions/${encodeURIComponent(exceptionId)}/retry`, token, {
    method: 'POST',
  })
}

export async function fetchRoutingConfig(token: string): Promise<RoutingConfigItem> {
  return req('/api/v1/routing/config', token)
}

export async function updateRoutingConfig(
  token: string,
  patch: Partial<RoutingConfigItem>,
): Promise<RoutingConfigItem> {
  return req('/api/v1/routing/config', token, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}

export async function updateCrossDepartmentTask(
  token: string,
  subtaskId: string,
  status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED',
): Promise<CrossDepartmentTaskItem> {
  return req(`/api/v1/routing/cross-department-tasks/${encodeURIComponent(subtaskId)}`, token, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  })
}

export async function fetchRoutingNotifications(
  token: string,
): Promise<{ items: SystemNotificationItem[]; unread_count: number }> {
  return req('/api/v1/routing/notifications', token)
}

export async function markRoutingNotificationRead(
  token: string,
  notificationId: string,
): Promise<{ notification_id: string; is_read: boolean }> {
  return req(`/api/v1/routing/notifications/${encodeURIComponent(notificationId)}/read`, token, {
    method: 'POST',
  })
}
