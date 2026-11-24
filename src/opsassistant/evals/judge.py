"""The groundedness judge (evaluation only): is a hand-back note supported by what it rests on?

The evidence for a note is the redacted ticket the model read, the text of the runbook
sections it cites and the results of the tools that ran on the ticket. The judge is a
model of its own (JUDGE_MODEL), and its verdicts are checked against human labels
(labels.py) before they are trusted.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import Field

from opsassistant.knowledge.ingest import load_runbooks
from opsassistant.llm.interface import (
    LLMAdapter,
    LLMCallError,
    Message,
    Usage,
    complete_structured,
)
from opsassistant.models import RunbookChunk, StrictModel
from opsassistant.workflow.prompts import escape_untrusted, load_prompt

PROMPT = load_prompt("judge_groundedness", "v2")


class GroundednessVerdict(StrictModel):
    grounded: bool
    issues: list[str] = Field(
        default_factory=list, description="Each claim the evidence does not support."
    )


@dataclass(frozen=True)
class HandBackNote:
    """What the model wrote when it handed a ticket back, and what it had to go on."""

    note: str
    cited_chunk_ids: list[str]
    tool_results: list[dict[str, Any]]
    ticket: str = ""
    """The redacted subject and body, as the model read them."""


@dataclass(frozen=True)
class Judgement:
    verdict: GroundednessVerdict | None
    """None when the judge failed."""
    error: str | None
    usage: Usage


@dataclass(frozen=True)
class Agreement:
    """The judge's verdicts against the reference labels on the same notes."""

    labelled: int
    agreed: int
    judge_errors: int
    disagreements: list[str] = field(default_factory=list)
    """Case IDs where the judge and the reference label differ."""
    labelled_by: dict[str, int] = field(default_factory=dict)
    """Who made the labels, and how many each."""

    @property
    def value(self) -> float | None:
        judged = self.labelled - self.judge_errors
        return self.agreed / judged if judged else None


def runbook_sections(folder: Path) -> dict[str, RunbookChunk]:
    """Every runbook section by chunk ID, straight from the runbook files."""
    return {chunk.chunk_id: chunk for chunk in load_runbooks(folder)}


class Judge:
    def __init__(
        self,
        llm: LLMAdapter,
        sections: Mapping[str, RunbookChunk],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._llm = llm
        self._sections = sections
        self._sleep = sleep

    @property
    def model(self) -> str:
        return self._llm.model

    def __call__(self, note: HandBackNote, case_id: str) -> Judgement:
        try:
            result = complete_structured(
                self._llm,
                PROMPT.ref,
                self._messages(note),
                GroundednessVerdict,
                sleep=self._sleep,
                ticket_id=case_id,
            )
        except LLMCallError as error:
            return Judgement(verdict=None, error=error.describe(), usage=error.usage)
        return Judgement(verdict=result.value, error=None, usage=result.usage)

    def _messages(self, note: HandBackNote) -> tuple[Message, ...]:
        sections = []
        for chunk_id in note.cited_chunk_ids:
            chunk = self._sections.get(chunk_id)
            if chunk is None:
                sections.append(f"[{chunk_id}] (no such runbook section)")
            else:
                sections.append(
                    f"[{chunk_id}] {chunk.title} / {chunk.section}\n{escape_untrusted(chunk.text)}"
                )
        evidence = (
            f"<ticket>\n{escape_untrusted(note.ticket)}\n</ticket>\n"
            f"<note>\n{escape_untrusted(note.note)}\n</note>\n"
            f"<runbooks>\n{chr(10).join(sections) or '(none cited)'}\n</runbooks>\n"
            f"<tool_results>\n{escape_untrusted(json.dumps(note.tool_results))}\n</tool_results>"
        )
        return (Message(role="system", content=PROMPT.text), Message(role="user", content=evidence))
