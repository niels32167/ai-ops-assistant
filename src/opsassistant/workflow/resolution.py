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
    Usage,
    complete_structured,
)
from opsassistant.models import (
    ActionRecord,
    ProposedAction,
    StrictModel,
    Ticket,
    TicketOutcomeKind,
    TriageResult,
)
from opsassistant.workflow.prompts import escape_untrusted, load_prompt
from opsassistant.workflow.triage import render_ticket

PROMPT = load_prompt("resolve", "v1")


class ProposeAction(StrictModel):
    kind: Literal["action"]
    tool: str
    args: dict[str, Any]
    reason: str = Field(min_length=1)
    source_chunk_ids: list[str] = Field(default_factory=list)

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


Decision = Annotated[ProposeAction | HandBack | EscalationRequest, Field(discriminator="kind")]


class ResolveOutput(RootModel[Decision]):
    pass


class Turn(StrictModel):
    """One proposed action and what came back: a tool result, a tool error or a denial."""

    proposal: ProposeAction
    feedback: dict[str, Any]


class ResolutionState(StrictModel):
    ticket: Ticket = Field(description="The redacted ticket.")
    triage: TriageResult
    turns: tuple[Turn, ...] = ()

    def with_turn(self, turn: Turn) -> ResolutionState:
        return self.model_copy(update={"turns": (*self.turns, turn)})


class Budget(StrictModel):
    """What one ticket has used so far, checked against the limits."""

    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0

    def plus(self, usage: Usage, steps: int = 0) -> Budget:
        return Budget(
            steps=self.steps + steps,
            tokens=self.tokens + usage.input_tokens + usage.output_tokens,
            cost_usd=self.cost_usd + usage.cost_usd,
        )


class Ending(StrictModel):
    """How a ticket ends once its internal note is through the action gate."""

    kind: TicketOutcomeKind
    queue: str | None = None
    note: str


class PausedTicket(StrictModel):
    """A ticket waiting on an approval request, with everything needed to resume it."""

    trace_id: str
    request_id: str
    state: ResolutionState
    pending: ProposeAction
    actions: list[ActionRecord]
    budget: Budget
    ending: Ending | None = None
    """Set when the pending action is the final internal note (e.g. in suggest mode):
    answering the request ends the ticket instead of resuming the Resolution step."""


def render_messages(state: ResolutionState) -> tuple[Message, ...]:
    messages = [
        Message(role="system", content=PROMPT.text),
        Message(
            role="user",
            content=(
                f"{render_ticket(state.ticket)}\n"
                f"<triage>\n{state.triage.model_dump_json()}\n</triage>"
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
        llm, PROMPT.ref, render_messages(state), ResolveOutput, tools, sleep=sleep
    )
