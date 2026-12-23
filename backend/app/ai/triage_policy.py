"""Deterministic policy guardrails and safe fallback for Phase 4.3 triage & routing."""

from collections.abc import Mapping, Sequence

from app.ai.triage_contracts import (
    TriageModelOutput,
    TriagePolicyDecision,
    TriagePriority,
)
from app.models.department import DepartmentDirectory
from app.models.grievance import Grievance, GrievancePriority
from app.services.category_policy import CategoryPolicy

_TRIAGE_PRIORITY_RANK: dict[TriagePriority, int] = {
    TriagePriority.P3: 1,
    TriagePriority.P2: 2,
    TriagePriority.P1: 3,
}


def map_grievance_priority_to_triage(priority_value: str) -> TriagePriority:
    """Map Phase 2/3 GrievancePriority (LOW/MEDIUM/HIGH/CRITICAL) to triage P1/P2/P3."""
    normalized = priority_value.strip().upper()
    if normalized == GrievancePriority.CRITICAL.value:
        return TriagePriority.P1
    if normalized == GrievancePriority.HIGH.value:
        return TriagePriority.P2
    return TriagePriority.P3


def map_triage_priority_to_grievance(
    triage_priority: TriagePriority,
    *,
    minimum_grievance_priority: str | None = None,
) -> GrievancePriority:
    """Map triage P1/P2/P3 back to GrievancePriority without lowering below policy floor."""
    if triage_priority == TriagePriority.P1:
        mapped = GrievancePriority.CRITICAL
    elif triage_priority == TriagePriority.P2:
        mapped = GrievancePriority.HIGH
    else:
        mapped = GrievancePriority.MEDIUM

    if minimum_grievance_priority is not None:
        order = {
            GrievancePriority.LOW: 1,
            GrievancePriority.MEDIUM: 2,
            GrievancePriority.HIGH: 3,
            GrievancePriority.CRITICAL: 4,
        }
        try:
            floor_enum = GrievancePriority(minimum_grievance_priority.strip().upper())
            if order[mapped] < order[floor_enum]:
                return floor_enum
            # Preserve LOW if policy floor is LOW and triage stayed at P3
            if triage_priority == TriagePriority.P3 and floor_enum == GrievancePriority.LOW:
                return GrievancePriority.LOW
        except ValueError:
            pass
    return mapped


def _max_triage_priority(a: TriagePriority, b: TriagePriority) -> TriagePriority:
    return a if _TRIAGE_PRIORITY_RANK[a] >= _TRIAGE_PRIORITY_RANK[b] else b


def build_triage_fallback(
    *,
    grievance: Grievance,
    policy_map: Mapping[str, CategoryPolicy],
    department_map: Mapping[str, DepartmentDirectory],
    reason_detail: str,
) -> TriagePolicyDecision:
    """Deterministic safe fallback when AI triage is unavailable, timed out, or malformed."""
    auth_policy = policy_map.get(grievance.category_id)
    cat_id = auth_policy.category_id if auth_policy else grievance.category_id
    cat_name = auth_policy.category if auth_policy else grievance.policy_category
    dept_id = auth_policy.responsible_department_id if auth_policy else grievance.department_id
    dept_obj = department_map.get(dept_id)
    dept_name = (
        dept_obj.department_name
        if dept_obj is not None
        else (auth_policy.responsible_department if auth_policy else grievance.policy_department_name)
    )
    floor_priority = _max_triage_priority(
        map_grievance_priority_to_triage(grievance.policy_default_priority),
        map_grievance_priority_to_triage(grievance.priority),
    )
    reasons = [
        f"AI triage fallback activated: {reason_detail}",
        "Mandatory human review required for deterministic fallback routing.",
    ]
    if grievance.policy_sensitive or grievance.policy_identity_hiding:
        reasons.append("Protected/sensitive grievance policy requires human review.")

    return TriagePolicyDecision(
        category_id=cat_id,
        category_name=cat_name,
        department_id=dept_id,
        department_name=dept_name,
        priority=floor_priority,
        confidence=0.0,
        reasoning_summary=(
            f"Deterministic policy fallback applied using Category Master '{cat_id}' "
            f"and Department '{dept_id}' because AI triage could not complete."
        ),
        evidence=(),
        requires_human_review=True,
        review_reasons=tuple(reasons),
        recommended_next_step=(
            f"Admin reviewer: verify category '{cat_id}', confirm department '{dept_name}', "
            "and assign an eligible department officer."
        ),
        policy_guardrail_applied=True,
        fallback_used=True,
        ai_auto_rejected=False,
        ai_auto_closed=False,
    )


def evaluate_triage_policy(
    *,
    grievance: Grievance,
    ai_output: TriageModelOutput,
    policy_map: Mapping[str, CategoryPolicy],
    department_map: Mapping[str, DepartmentDirectory],
    low_confidence_threshold: float,
    high_risk_priorities: Sequence[str],
) -> TriagePolicyDecision:
    """Apply deterministic safety and policy guardrails over advisory AI triage output."""
    review_reasons: list[str] = []
    guardrail_applied = False
    requires_human_review = False

    # 1. Category validation against authoritative Category Master
    suggested_cat = (
        policy_map.get(ai_output.category_id) if ai_output.category_id else None
    )
    auth_policy = policy_map.get(grievance.category_id)
    if suggested_cat is not None:
        effective_cat = suggested_cat
    elif auth_policy is not None:
        effective_cat = auth_policy
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append(
            "AI category recommendation was missing or unapproved; retained authoritative category."
        )
    else:
        return build_triage_fallback(
            grievance=grievance,
            policy_map=policy_map,
            department_map=department_map,
            reason_detail="Authoritative category unavailable in Category Master.",
        )

    # 2. Department validation against Department Directory
    suggested_dept = (
        department_map.get(ai_output.department_id) if ai_output.department_id else None
    )
    default_dept_id = effective_cat.responsible_department_id
    if suggested_dept is not None:
        effective_dept_id = suggested_dept.department_id
        effective_dept_name = suggested_dept.department_name
        if effective_dept_id != default_dept_id:
            requires_human_review = True
            guardrail_applied = True
            review_reasons.append(
                f"AI suggested department '{effective_dept_id}' differs from Category Master default '{default_dept_id}'."
            )
    else:
        effective_dept_id = default_dept_id
        dept_obj = department_map.get(default_dept_id)
        effective_dept_name = (
            dept_obj.department_name if dept_obj else effective_cat.responsible_department
        )
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append(
            "AI department recommendation was missing or unapproved; routed to Category Master default department."
        )

    # 3. Priority floor enforcement (policy may elevate; AI/low-confidence never lowers)
    policy_floor = _max_triage_priority(
        map_grievance_priority_to_triage(grievance.policy_default_priority),
        _max_triage_priority(
            map_grievance_priority_to_triage(effective_cat.default_priority),
            map_grievance_priority_to_triage(grievance.priority),
        ),
    )
    effective_priority = ai_output.priority
    if _TRIAGE_PRIORITY_RANK[effective_priority] < _TRIAGE_PRIORITY_RANK[policy_floor]:
        effective_priority = policy_floor
        guardrail_applied = True
        review_reasons.append(
            f"Priority elevated to '{policy_floor.value}' by deterministic Category Master policy floor."
        )

    # 4. Low-confidence guardrail (forces human review; NEVER lowers priority)
    if ai_output.confidence < low_confidence_threshold:
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append(
            f"AI confidence ({ai_output.confidence:.2f}) is below threshold ({low_confidence_threshold:.2f})."
        )

    # 5. Uncertainty notes from model trigger human review
    if ai_output.uncertainty_notes:
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append("AI reported classification uncertainty requiring human verification.")

    # 6. High-risk priority (e.g. P1) & protected policy flags always require human review
    high_risk_set = {p.strip().upper() for p in high_risk_priorities if p.strip()}
    if effective_priority.value in high_risk_set:
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append(
            f"High-risk priority '{effective_priority.value}' requires mandatory human review."
        )

    if (
        grievance.policy_sensitive
        or grievance.policy_identity_hiding
        or grievance.policy_requires_human_review
        or effective_cat.sensitive
        or effective_cat.identity_hiding
        or effective_cat.requires_human_review
    ):
        requires_human_review = True
        guardrail_applied = True
        review_reasons.append(
            "Protected, sensitive, or policy-restricted category requires mandatory human review."
        )

    return TriagePolicyDecision(
        category_id=effective_cat.category_id,
        category_name=effective_cat.category,
        department_id=effective_dept_id,
        department_name=effective_dept_name,
        priority=effective_priority,
        confidence=ai_output.confidence,
        reasoning_summary=ai_output.reasoning_summary,
        evidence=tuple(ai_output.evidence),
        requires_human_review=requires_human_review,
        review_reasons=tuple(review_reasons),
        recommended_next_step=ai_output.recommended_next_step,
        policy_guardrail_applied=guardrail_applied,
        fallback_used=False,
        ai_auto_rejected=False,
        ai_auto_closed=False,
    )
