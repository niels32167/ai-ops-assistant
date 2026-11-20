"""The Resolution step (ADR-0003): the one place where the model chooses what to do next.

Each turn the model returns exactly one decision: a proposed action, a hand-back note
or an escalation request. The loop state is plain data, so a ticket paused on an
approval request can be stored and resumed later.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import Field, RootModel

from opsassistant.llm.interface import (
    LLMAdapter,
    LLMResult,
    Message,
    ToolSpec,
    complete_structured,
)
from opsassistant.models import (
    ProposedAction,
    RunbookChunk,
    StrictModel,
    Ticket,
    TriageResult,
)
from opsassistant.workflow.prompts import escape_untrusted, load_prompt
from opsassistant.workflow.triage import render_ticket

PROMPT = load_prompt("resolve", "v2")


class ActionDecision(StrictModel):
    """The model proposes one tool call."""

    kind: Literal["action"]
    tool: str
    args: dict[str, Any]
    reason: str = Field(min_length=1)
    source_chunk_ids: list[str] = Field(default_factory=list)

    @classmethod
    def from_proposed_action(cls, action: ProposedAction) -> ActionDecision:
        return cls(kind="action", **action.model_dump())

    def to_proposed_action(self) -> ProposedAction:
        return ProposedAction(
            tool=self.tool,
            args=self.args,
            reason=self.reason,
            source_chunk_ids=self.source_chunk_ids,
        )


class HandBack(StrictModel):
    kind: Literal["hand_back"]
    note: str = Field(min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)


class EscalationRequest(StrictModel):
    kind: Literal["escalation"]
    reason: str = Field(min_length=1)


Decision = Annotated[ActionDecision | HandBack | EscalationRequest, Field(discriminator="kind")]


class ResolveOutput(RootModel[Decision]):
    pass


class Turn(StrictModel):
    """One proposed action and what came back: a tool result, a tool error or a denial."""

    proposal: ActionDecision
    feedback: dict[str, Any]


class ResolutionState(StrictModel):
    ticket: Ticket = Field(description="The redacted ticket.")
    triage: TriageResult
    chunks: tuple[RunbookChunk, ...] = ()
    """Every section of each runbook retrieval found for this ticket."""
    turns: tuple[Turn, ...] = ()

    def with_turn(self, turn: Turn) -> ResolutionState:
        return self.model_copy(update={"turns": (*self.turns, turn)})


def render_chunks(chunks: tuple[RunbookChunk, ...]) -> str:
    return "\n\n".join(
        f"[{chunk.chunk_id}] {chunk.title} / {chunk.section}\n{escape_untrusted(chunk.text)}"
        for chunk in chunks
    )


def render_messages(state: ResolutionState) -> tuple[Message, ...]:
    messages = [
        Message(role="system", content=PROMPT.text),
        Message(
            role="user",
            content=(
                f"{render_ticket(state.ticket)}\n"
                f"<triage>\n{state.triage.model_dump_json()}\n</triage>\n"
                f"<runbooks>\n{render_chunks(state.chunks)}\n</runbooks>"
            ),
        ),
    ]
    for turn in state.turns:
        messages.append(Message(role="assistant", content=turn.proposal.model_dump_json()))
        feedback = escape_untrusted(json.dumps(turn.feedback))
        messages.append(Message(role="user", content=f"<result>\n{feedback}\n</result>"))
    return tuple(messages)


def resolve(
    llm: LLMAdapter,
    state: ResolutionState,
    tools: tuple[ToolSpec, ...],
    sleep: Callable[[float], None],
) -> LLMResult[ResolveOutput]:
    return complete_structured(
        llm,
        PROMPT.ref,
        render_messages(state),
        ResolveOutput,
        tools,
        sleep=sleep,
        ticket_id=state.ticket.id,
    )
