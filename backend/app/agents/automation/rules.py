"""Deterministic, explainable rule engine for Phase 4.13 controlled workflow automation."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.ai.sla_engine import SlaAssessment, SlaRiskLevel
from app.models.automation import AutomationActionType, AutomationTaskType

_ACTIVE_GRIEVANCE_STATUSES = frozenset(
    {
        "SUBMITTED",
        "UNDER_HUMAN_REVIEW",
        "ASSIGNED",
        "IN_PROGRESS",
        "DISPUTED",
        "REOPENED",
    }
)


@dataclass(frozen=True)
class AutomationRule:
    """Bounded deterministic rule definition (no arbitrary code execution)."""

    rule_id: str
    version: str
    preconditions_summary: str
    priority: str
    department_scope: str
    action_type: AutomationActionType
    task_type: AutomationTaskType
    requires_approval: bool = True


@dataclass(frozen=True)
class AutomationGrievanceFacts:
    """Minimal, PII-free facts snapshot evaluated by the deterministic rule engine."""

    grievance_id: str
    department_id: str | None
    status: str
    sla_due_at: datetime | None
    sla_assessment: SlaAssessment | None
    has_active_assignment: bool
    has_pending_recommendation: bool
    has_insufficient_evidence: bool
    has_pending_communication: bool


@dataclass(frozen=True)
class RuleEvaluationMatch:
    """Deterministic rule match with explainable reason and idempotency key."""

    rule: AutomationRule
    reason: str
    idempotency_key: str
    context: dict[str, Any]


AUTOMATION_RULE_REGISTRY: tuple[AutomationRule, ...] = (
    AutomationRule(
        rule_id="RULE_SLA_BREACHED_ESCALATION",
        version="v1",
        preconditions_summary="Active grievance with SLA risk BREACHED or HIGH_BREACH_RISK.",
        priority="CRITICAL",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.RECOMMEND_ESCALATION,
        task_type=AutomationTaskType.ESCALATION_REVIEW,
        requires_approval=True,
    ),
    AutomationRule(
        rule_id="RULE_SLA_AT_RISK_FOLLOW_UP",
        version="v1",
        preconditions_summary="Active grievance with SLA risk AT_RISK.",
        priority="HIGH",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.CREATE_FOLLOW_UP_TASK,
        task_type=AutomationTaskType.SLA_FOLLOW_UP,
        requires_approval=True,
    ),
    AutomationRule(
        rule_id="RULE_UNASSIGNED_GRIEVANCE_ROUTING",
        version="v1",
        preconditions_summary="Active grievance in SUBMITTED or UNDER_HUMAN_REVIEW without active assignment.",
        priority="HIGH",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.RECOMMEND_OFFICER_ASSIGNMENT,
        task_type=AutomationTaskType.SLA_FOLLOW_UP,
        requires_approval=True,
    ),
    AutomationRule(
        rule_id="RULE_PENDING_RECOMMENDATION_REVIEW",
        version="v1",
        preconditions_summary="Resolution recommendation is in DRAFT or PENDING_REVIEW.",
        priority="MEDIUM",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.PREPARE_WORKFLOW_CONTINUATION,
        task_type=AutomationTaskType.RECOMMENDATION_REVIEW,
        requires_approval=True,
    ),
    AutomationRule(
        rule_id="RULE_EVIDENCE_GAP_FOLLOW_UP",
        version="v1",
        preconditions_summary="Latest recommendation flagged insufficient_evidence.",
        priority="MEDIUM",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.REQUEST_MISSING_EVIDENCE,
        task_type=AutomationTaskType.EVIDENCE_FOLLOW_UP,
        requires_approval=True,
    ),
    AutomationRule(
        rule_id="RULE_COMMUNICATION_DRAFT_REVIEW",
        version="v1",
        preconditions_summary="Citizen communication draft is in DRAFT or PENDING_REVIEW.",
        priority="MEDIUM",
        department_scope="DEPARTMENT_SCOPED",
        action_type=AutomationActionType.RECOMMEND_CITIZEN_UPDATE,
        task_type=AutomationTaskType.COMMUNICATION_REVIEW,
        requires_approval=True,
    ),
)


def evaluate_automation_rules(facts: AutomationGrievanceFacts) -> list[RuleEvaluationMatch]:
    """Evaluate bounded deterministic rules against PII-free grievance facts."""
    matches: list[RuleEvaluationMatch] = []
    if facts.status not in _ACTIVE_GRIEVANCE_STATUSES:
        return matches

    sla = facts.sla_assessment
    for rule in AUTOMATION_RULE_REGISTRY:
        idem_key = f"{rule.rule_id}:{rule.version}:{facts.grievance_id}"
        if rule.rule_id == "RULE_SLA_BREACHED_ESCALATION" and sla is not None:
            if sla.risk_level in {SlaRiskLevel.BREACHED, SlaRiskLevel.HIGH_BREACH_RISK}:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason=(
                            f"SLA risk is {sla.risk_level.value} "
                            f"(utilization={sla.utilization_ratio:.2f}). Human escalation review recommended."
                        ),
                        idempotency_key=idem_key,
                        context={
                            "sla_risk_level": sla.risk_level.value,
                            "utilization_ratio": round(sla.utilization_ratio, 4),
                            "remaining_hours": round(sla.remaining_hours, 2),
                        },
                    )
                )
        elif rule.rule_id == "RULE_SLA_AT_RISK_FOLLOW_UP" and sla is not None:
            if sla.risk_level == SlaRiskLevel.AT_RISK:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason=(
                            f"SLA risk is AT_RISK (utilization={sla.utilization_ratio:.2f}). "
                            "Officer SLA follow-up task recommended."
                        ),
                        idempotency_key=idem_key,
                        context={
                            "sla_risk_level": sla.risk_level.value,
                            "utilization_ratio": round(sla.utilization_ratio, 4),
                        },
                    )
                )
        elif rule.rule_id == "RULE_UNASSIGNED_GRIEVANCE_ROUTING":
            if not facts.has_active_assignment and facts.status in {"SUBMITTED", "UNDER_HUMAN_REVIEW"}:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason="Active grievance has no active officer assignment; assignment review recommended.",
                        idempotency_key=idem_key,
                        context={"grievance_status": facts.status},
                    )
                )
        elif rule.rule_id == "RULE_PENDING_RECOMMENDATION_REVIEW":
            if facts.has_pending_recommendation:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason="A resolution recommendation is awaiting officer/admin review.",
                        idempotency_key=idem_key,
                        context={"pending_recommendation": True},
                    )
                )
        elif rule.rule_id == "RULE_EVIDENCE_GAP_FOLLOW_UP":
            if facts.has_insufficient_evidence:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason="Latest recommendation flagged insufficient policy/case evidence; follow-up recommended.",
                        idempotency_key=idem_key,
                        context={"insufficient_evidence": True},
                    )
                )
        elif rule.rule_id == "RULE_COMMUNICATION_DRAFT_REVIEW":
            if facts.has_pending_communication:
                matches.append(
                    RuleEvaluationMatch(
                        rule=rule,
                        reason="A citizen communication draft is awaiting officer approval before sending.",
                        idempotency_key=idem_key,
                        context={"pending_communication": True},
                    )
                )

    return matches
