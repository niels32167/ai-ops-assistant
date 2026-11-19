"""Versioned prompt files. A prompt is ``<name>_<version>.md`` in this folder."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from opsassistant.llm.interface import PromptRef


@dataclass(frozen=True)
class Prompt:
    ref: PromptRef
    text: str


def load_prompt(name: str, version: str) -> Prompt:
    ref = PromptRef(name=name, version=version)
    text = resources.files(__package__).joinpath(f"{ref.id}.md").read_text(encoding="utf-8")
    return Prompt(ref=ref, text=text)
