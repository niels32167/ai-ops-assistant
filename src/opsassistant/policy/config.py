"""The policy file (config/policy.yaml). See docs/reference/policy-spec.md."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field

from opsassistant.models import Category, Mode, StrictModel


class TicketGateConfig(StrictModel):
    security_queue: str = Field(description="Where tickets with a guardrail flag go.")
    never_automate_categories: dict[Category, str] = Field(
        description="Category -> queue. These categories are always escalated."
    )
    min_triage_confidence: float = Field(ge=0.0, le=1.0)
    default_queue: str


class PolicyConfig(StrictModel):
    mode: Mode
    ticket_gate: TicketGateConfig

    @classmethod
    def from_yaml(cls, text: str) -> PolicyConfig:
        return cls.model_validate(yaml.safe_load(text))

    @classmethod
    def load(cls, path: Path) -> PolicyConfig:
        return cls.from_yaml(path.read_text(encoding="utf-8"))
