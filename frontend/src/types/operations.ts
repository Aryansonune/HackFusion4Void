/** Strictly typed frontend contracts aligned with Phase 3 & Phase 4.6 FastAPI DTOs. */

export type SlaRiskLevel = 'BREACHED' | 'HIGH_BREACH_RISK' | 'AT_RISK' | 'NORMAL'

export type AdminAdjudicateAction = 'REOPEN' | 'CLOSE' | 'REJECT'

export interface SlaAlertItem {
  grievance_id: string
  title: string
  category_id: string
  department_id: string
  status: string
  priority: string
  broad_location_taluka: string
  policy_sensitive: boolean
  policy_identity_hiding: boolean
  created_at: string
  sla_due_at: string
  elapsed_hours: number
  remaining_hours: number
  utilization_ratio: number
  risk_level: SlaRiskLevel
  recommended_action: string
  has_active_escalation: boolean
}

export interface SlaAlertListResponse {
  items: SlaAlertItem[]
  total: number
  skipped_invalid_records: number
  risk_counts: Record<string, number>
}

export interface SlaEscalationResponse {
  escalation_id: string
  grievance_id: string
  department_id: string
  action_type: 'SLA_ESCALATION'
  status: 'ACTIVE' | 'RESOLVED'
  risk_level: SlaRiskLevel
  mock_webhook_id: string
  is_mock_dispatch: boolean
  dispatch_outcome: 'MOCK_DISPATCHED'
  triggered_by_user_id: string
  grievance_status_unchanged: boolean
  created_at: string
}

export interface OperationalGrievanceListItem {
  grievance_id: string
  category_id: string
  department_id: string
  policy_category: string
  policy_subcategory: string
  policy_department_name: string
  policy_sla_days: number
  policy_sensitive: boolean
  policy_identity_hiding: boolean
  policy_requires_human_review: boolean
  status: string
  priority: string
  sla_due_at: string
  created_at: string
  updated_at: string
  reopened_count: number
}

export interface OperationalGrievanceListResponse {
  items: OperationalGrievanceListItem[]
  total: number
  limit: number
  offset: number
}

export interface InternalHistoryEntry {
  history_id: string
  from_status: string | null
  to_status: string
  actor_type: string
  actor_user_id: string | null
  citizen_summary: string
  internal_note: string | null
  outcome_summary: string | null
  outcome_actor: string | null
  outcome_at: string | null
  created_at: string
}

export interface OperationalGrievanceDetail {
  grievance_id: string
  category_id: string
  department_id: string
  policy_category: string
  policy_subcategory: string
  policy_department_name: string
  status: string
  priority: string
  resolution_summary: string | null
  resolution_actor: string | null
  history: InternalHistoryEntry[]
}

export interface AdminAdjudicatePayload {
  action: AdminAdjudicateAction
  citizen_summary: string
  internal_note?: string | null
  rejection_reason?: string | null
}
