"""Settings that come from the environment rather than from the policy file."""

from __future__ import annotations

import os
from collections.abc import Mapping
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
