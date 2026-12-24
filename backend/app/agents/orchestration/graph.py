"""Compiled LangGraph StateGraph builder for Phase 4.12 grievance orchestration."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.agents.orchestration.nodes import (
    communication_draft_node,
    communication_gate_node,
    completion_node,
    duplicate_detection_node,
    initialize_node,
    investigation_context_node,
    knowledge_retrieval_node,
    recommendation_gate_node,
    recommendation_node,
    triage_node,
)
from app.agents.orchestration.routing import (
    route_after_communication,
    route_after_duplicates,
    route_after_initialize,
    route_after_investigation,
    route_after_recommendation,
    route_after_recommendation_gate,
    route_after_retrieval,
    route_after_triage,
)
from app.agents.orchestration.state import OrchestrationState


def build_grievance_orchestration_graph(checkpointer: BaseCheckpointSaver):
    """Build and compile the human-gated grievance orchestration StateGraph."""
    builder = StateGraph(OrchestrationState)

    builder.add_node("initialize", initialize_node)
    builder.add_node("triage", triage_node)
    builder.add_node("duplicate_detection", duplicate_detection_node)
    builder.add_node("knowledge_retrieval", knowledge_retrieval_node)
    builder.add_node("investigation_context", investigation_context_node)
    builder.add_node("recommendation", recommendation_node)
    builder.add_node("recommendation_gate", recommendation_gate_node)
    builder.add_node("communication_draft", communication_draft_node)
    builder.add_node("communication_gate", communication_gate_node)
    builder.add_node("completion", completion_node)

    builder.add_edge(START, "initialize")
    builder.add_conditional_edges(
        "initialize",
        route_after_initialize,
        {"triage": "triage", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "triage",
        route_after_triage,
        {"duplicate_detection": "duplicate_detection", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "duplicate_detection",
        route_after_duplicates,
        {"knowledge_retrieval": "knowledge_retrieval", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "knowledge_retrieval",
        route_after_retrieval,
        {"investigation_context": "investigation_context", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "investigation_context",
        route_after_investigation,
        {"recommendation": "recommendation", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "recommendation",
        route_after_recommendation,
        {"recommendation_gate": "recommendation_gate", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "recommendation_gate",
        route_after_recommendation_gate,
        {"communication_draft": "communication_draft", "completion": "completion"},
    )
    builder.add_conditional_edges(
        "communication_draft",
        route_after_communication,
        {"communication_gate": "communication_gate", "completion": "completion"},
    )
    builder.add_edge("communication_gate", "completion")
    builder.add_edge("completion", END)

    return builder.compile(checkpointer=checkpointer)
