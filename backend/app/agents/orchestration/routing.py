"""Conditional routing functions for the Phase 4.12 LangGraph workflow."""

from app.agents.orchestration.state import OrchestrationState


def route_after_initialize(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    return "triage"


def route_after_triage(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    return "duplicate_detection"


def route_after_duplicates(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    return "knowledge_retrieval"


def route_after_retrieval(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    return "investigation_context"


def route_after_investigation(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    inv = state.get("investigation_context") or {}
    if inv.get("sufficient_for_recommendation", True):
        return "recommendation"
    return "completion"


def route_after_recommendation(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    rec = state.get("recommendation_result") or {}
    if rec.get("recommendation_id"):
        return "recommendation_gate"
    return "completion"


def route_after_recommendation_gate(state: OrchestrationState) -> str:
    decisions = state.get("approval_decisions") or {}
    rec_decision = decisions.get("recommendation_review") or {}
    action = str(rec_decision.get("action") or "").upper()
    if action in {"APPROVED", "PROCEED_WITH_WARNINGS"}:
        return "communication_draft"
    return "completion"


def route_after_communication(state: OrchestrationState) -> str:
    if state.get("failed_stage"):
        return "completion"
    comm = state.get("communication_draft_result") or {}
    if comm.get("communication_id"):
        return "communication_gate"
    return "completion"
