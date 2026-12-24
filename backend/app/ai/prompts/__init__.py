"""Versioned prompt templates for Phase 4 foundation, intake, triage, RAG, recommendations, and communications."""

from app.ai.prompts.communication import COMMUNICATION_PROMPTS
from app.ai.prompts.foundation import FOUNDATION_PROMPTS
from app.ai.prompts.intake import INTAKE_PROMPTS
from app.ai.prompts.rag import RAG_PROMPTS
from app.ai.prompts.recommendation import RECOMMENDATION_PROMPTS
from app.ai.prompts.triage import TRIAGE_PROMPTS

__all__ = [
    "COMMUNICATION_PROMPTS",
    "FOUNDATION_PROMPTS",
    "INTAKE_PROMPTS",
    "RAG_PROMPTS",
    "RECOMMENDATION_PROMPTS",
    "TRIAGE_PROMPTS",
]
