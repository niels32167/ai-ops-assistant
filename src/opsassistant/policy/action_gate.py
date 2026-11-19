"""The action gate: runs on every proposed action, read tools and ticket comments included.

The deny-list is checked first (rule forbidden_target). Then the rules from the policy
file run in order and the first match wins. Nothing matched means the configured
default (an approval request). Finally the mode caps the outcome; it can only make it
stricter. The gate never looks at triage confidence.
"""

from __future__ import annotations

from fnmatch import fnmatchcase

from opsassistant.models import (
    ActionGateDecision,
    ActionGateOutcome,
    ActionTarget,
    Mode,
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


def _rules(
    action: ProposedAction, risk: RiskLevel, target: ActionTarget, config: ActionGateConfig
) -> tuple[ActionGateOutcome, str, str]:
    forbidden = _forbidden(target, config.deny_targets)
    if forbidden is not None:
        return ActionGateOutcome.denial, "forbidden_target", f"{forbidden} is on the deny-list."
    for rule in config.rules:
        if _matches(rule.when, action, risk, target):
            return (
                rule.then,
                rule.id,
                f"Rule '{rule.id}' matched {action.tool} (risk {risk.value}).",
            )
    return (
        config.default,
        "default",
        f"No rule matched {action.tool} (risk {risk.value}); default applies.",
    )


def _ceiling(outcome: ActionGateOutcome, risk: RiskLevel, mode: Mode) -> ActionGateOutcome:
    """The strictest outcome the mode permits. Reads are never capped."""
    if risk is RiskLevel.read or outcome is ActionGateOutcome.denial:
        return outcome
    if mode is Mode.shadow:
        return ActionGateOutcome.denial
    if mode is Mode.suggest:
        return ActionGateOutcome.approval_request
    return outcome


def decide(
    action: ProposedAction,
    risk: RiskLevel,
    target: ActionTarget,
    mode: Mode,
    config: ActionGateConfig,
) -> ActionGateDecision:
    rule_outcome, rule_id, explanation = _rules(action, risk, target, config)
    outcome = _ceiling(rule_outcome, risk, mode)
    capped = outcome is not rule_outcome
    if capped:
        explanation += (
            f" {mode.value.capitalize()} mode makes it {outcome.value} "
            f"instead of {rule_outcome.value}."
        )
    return ActionGateDecision(
        outcome=outcome,
        rule_id=rule_id,
        rule_outcome=rule_outcome,
        capped_by_mode=capped,
        explanation=explanation,
    )
