"""Settings that come from the environment rather than from the policy file."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from opsassistant.policy.config import PolicyConfig


def load_policy(path: Path, environ: Mapping[str, str] | None = None) -> PolicyConfig:
    """Load the policy file. ``MODE`` in the environment overrides the file's mode,
    so the kill switch (``MODE=shadow``) needs no edit to the file."""
    environ = os.environ if environ is None else environ
    policy = PolicyConfig.load(path)
    mode = environ.get("MODE")
    if mode:
        policy = PolicyConfig.model_validate({**policy.model_dump(), "mode": mode})
    return policy


@dataclass(frozen=True)
class Limits:
    """Hard limits per ticket. Exceeding one stops the ticket and escalates it.

    The defaults are sized from a live trace (ADR-0011): following two runbooks, such
    as RB-004 with RB-002 first, takes about 10 turns and 38,000 tokens.
    """

    max_steps: int = 12
    """Resolution step turns, the final hand-back or escalation included."""
    max_tokens_per_ticket: int = 50_000
    max_cost_per_ticket: float = 0.05
    """In US dollars."""

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Limits:
        environ = os.environ if environ is None else environ
        default = cls()
        return cls(
            max_steps=int(environ.get("MAX_STEPS") or default.max_steps),
            max_tokens_per_ticket=int(
                environ.get("MAX_TOKENS_PER_TICKET") or default.max_tokens_per_ticket
            ),
            max_cost_per_ticket=float(
                environ.get("MAX_COST_PER_TICKET") or default.max_cost_per_ticket
            ),
        )
