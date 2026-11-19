"""The action gate: runs on every proposed action, read tools and ticket comments included.

The deny-list is checked first (rule forbidden_target). Then the rules from the policy
file run in order and the first match wins. Nothing matched means the configured
default (an approval request). The gate never looks at triage confidence.
"""

from __future__ import annotations

from fnmatch import fnmatchcase

from opsassistant.models import (
    ActionGateDecision,
    ActionGateOutcome,
    ActionTarget,
    ProposedAction,
    RiskLevel,
)
from opsassistant.policy.config import ActionGateConfig, DenyTargets, RuleCondition


def _forbidden(target: ActionTarget, deny: DenyTargets) -> str | None:
    for group in target.groups:
        if any(fnmatchcase(group, pattern) for pattern in deny.groups):
            return f"group '{group}'"
    for host in target.hosts:
        if any(fnmatchcase(host, pattern) for pattern in deny.hosts):
            return f"host '{host}'"
    return None


def _matches(
    condition: RuleCondition, action: ProposedAction, risk: RiskLevel, target: ActionTarget
) -> bool:
    if condition.tool is not None and condition.tool != action.tool:
        return False
    if condition.risk is not None and condition.risk is not risk:
        return False
    if condition.env_not is not None and target.env in (None, condition.env_not):
        return False
    if condition.args is not None:
        return all(action.args.get(key) == value for key, value in condition.args.items())
    return True


def decide(
    action: ProposedAction, risk: RiskLevel, target: ActionTarget, config: ActionGateConfig
) -> ActionGateDecision:
    forbidden = _forbidden(target, config.deny_targets)
    if forbidden is not None:
        return ActionGateDecision(
            outcome=ActionGateOutcome.denial,
            rule_id="forbidden_target",
            capped_by_mode=False,
            explanation=f"{forbidden} is on the deny-list.",
        )
    for rule in config.rules:
        if _matches(rule.when, action, risk, target):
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
