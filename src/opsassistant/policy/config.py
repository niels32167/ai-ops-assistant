"""The policy file (config/policy.yaml). See docs/reference/policy-spec.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import Field

from opsassistant.models import ActionGateOutcome, Category, Mode, RiskLevel, StrictModel


class TicketGateConfig(StrictModel):
    security_queue: str = Field(description="Where tickets with a guardrail flag go.")
    never_automate_categories: dict[Category, str] = Field(
        description="Category -> queue. These categories are always escalated."
    )
    min_triage_confidence: float = Field(ge=0.0, le=1.0)
    default_queue: str


class RuleCondition(StrictModel):
    """Every field that is set must match. An empty condition matches everything."""

    tool: str | None = None
    risk: RiskLevel | None = None
    args: dict[str, Any] | None = None
    env_not: str | None = Field(
        default=None, description="Matches when the target's environment is known and differs."
    )


class ActionRule(StrictModel):
    id: str
    when: RuleCondition
    then: ActionGateOutcome


class DenyTargets(StrictModel):
    """Glob patterns. A matching target is always denied, whatever the rules or approvers say."""

    groups: list[str] = Field(default_factory=list)
    hosts: list[str] = Field(default_factory=list)


class ActionGateConfig(StrictModel):
    default: ActionGateOutcome
    deny_targets: DenyTargets
    rules: list[ActionRule]


class ApprovalConfig(StrictModel):
    approvers: list[str] = Field(description="The people with the approver role.")
    timeout_minutes: int = Field(default=60, gt=0)


class PolicyConfig(StrictModel):
    mode: Mode
    ticket_gate: TicketGateConfig
    action_gate: ActionGateConfig
    approval: ApprovalConfig

    @classmethod
    def from_yaml(cls, text: str) -> PolicyConfig:
        return cls.model_validate(yaml.safe_load(text))

    @classmethod
    def load(cls, path: Path) -> PolicyConfig:
        return cls.from_yaml(path.read_text(encoding="utf-8"))
