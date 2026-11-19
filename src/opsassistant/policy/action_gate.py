"""The action gate: runs on every proposed action, read tools and ticket comments included.

Rules come from the policy file and run in order; the first match wins. Nothing
matched means the configured default (an approval request). The gate never looks
at triage confidence.
"""

from __future__ import annotations

from opsassistant.models import ActionGateDecision, ProposedAction, RiskLevel
from opsassistant.policy.config import ActionGateConfig, RuleCondition


def _matches(condition: RuleCondition, action: ProposedAction, risk: RiskLevel) -> bool:
    if condition.tool is not None and condition.tool != action.tool:
        return False
    if condition.risk is not None and condition.risk is not risk:
        return False
    if condition.args is not None:
        return all(action.args.get(key) == value for key, value in condition.args.items())
    return True


def decide(action: ProposedAction, risk: RiskLevel, config: ActionGateConfig) -> ActionGateDecision:
    for rule in config.rules:
        if _matches(rule.when, action, risk):
            return ActionGateDecision(
                outcome=rule.then,
                rule_id=rule.id,
                capped_by_mode=False,
                explanation=f"Rule '{rule.id}' matched {action.tool} (risk {risk.value}).",
            )
    return ActionGateDecision(
        outcome=config.default,
        rule_id="default",
        capped_by_mode=False,
        explanation=f"No rule matched {action.tool} (risk {risk.value}); default applies.",
    )
