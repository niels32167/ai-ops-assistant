"""The Resolution step (ADR-0003): the one place where the model chooses what to do next.

In this first slice its only possible decision is a hand-back note. Proposed actions
and escalation requests join the schema in issue 04.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from opsassistant.llm.interface import LLMAdapter, LLMResult, Message, complete_structured
from opsassistant.models import StrictModel, Ticket, TriageResult
from opsassistant.workflow.prompts import load_prompt
from opsassistant.workflow.triage import render_ticket

PROMPT = load_prompt("resolve", "v1")


class HandBack(StrictModel):
    kind: Literal["hand_back"]
    note: str = Field(min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)


def resolve(llm: LLMAdapter, ticket: Ticket, triage: TriageResult) -> LLMResult[HandBack]:
    messages = (
        Message(role="system", content=PROMPT.text),
        Message(
            role="user",
            content=f"{render_ticket(ticket)}\n<triage>\n{triage.model_dump_json()}\n</triage>",
        ),
    )
    return complete_structured(llm, PROMPT.ref, messages, HandBack)
