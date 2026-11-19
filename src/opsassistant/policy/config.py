"""The policy file (config/policy.yaml). Grows with the gates in later issues."""

from __future__ import annotations

from pathlib import Path

import yaml

from opsassistant.models import Mode, StrictModel


class PolicyConfig(StrictModel):
    mode: Mode

    @classmethod
    def from_yaml(cls, text: str) -> PolicyConfig:
        return cls.model_validate(yaml.safe_load(text))

    @classmethod
    def load(cls, path: Path) -> PolicyConfig:
        return cls.from_yaml(path.read_text(encoding="utf-8"))
