"""Phase 4.13 Controlled Workflow Automation package."""

from app.agents.automation.rules import (
    AUTOMATION_RULE_REGISTRY,
    AutomationGrievanceFacts,
    AutomationRule,
    RuleEvaluationMatch,
    evaluate_automation_rules,
)

__all__ = [
    "AUTOMATION_RULE_REGISTRY",
    "AutomationGrievanceFacts",
    "AutomationRule",
    "RuleEvaluationMatch",
    "evaluate_automation_rules",
]
