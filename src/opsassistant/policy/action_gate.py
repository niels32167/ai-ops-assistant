"""The action gate. A stub that allows every action; the real rules come in issues 04-07."""

from __future__ import annotations

from opsassistant.models import ActionGateDecision, ActionGateOutcome, ProposedAction
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import Tool


def decide(action: ProposedAction, tool: Tool, policy: PolicyConfig) -> ActionGateDecision:
    return ActionGateDecision(
        outcome=ActionGateOutcome.allowed,
        rule_id="stub_allow",
        capped_by_mode=False,
        explanation="Action gate stub: every action is allowed.",
    )
