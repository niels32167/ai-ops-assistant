"""What a ticket carries across a pause: its budget so far, and how it will end."""

from __future__ import annotations

from opsassistant.config import Limits
from opsassistant.llm.interface import Usage
from opsassistant.models import (
    ActionRecord,
    ProposedAction,
    StrictModel,
    Ticket,
    TicketOutcomeKind,
    TriageResult,
)
from opsassistant.workflow.resolution import ResolutionState


class Budget(StrictModel):
    """What one ticket has used so far, checked against the limits."""

    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0

    def plus(self, usage: Usage, steps: int = 0) -> Budget:
        return Budget(
            steps=self.steps + steps,
            tokens=self.tokens + usage.tokens,
            cost_usd=self.cost_usd + usage.cost_usd,
        )

    def steps_exhausted(self, limits: Limits) -> str | None:
        if self.steps >= limits.max_steps:
            return f"Step limit reached: {limits.max_steps} Resolution step turns."
        return None

    def usage_exceeded(self, limits: Limits) -> str | None:
        if self.tokens > limits.max_tokens_per_ticket:
            return f"Token limit reached: {self.tokens} of {limits.max_tokens_per_ticket}."
        if self.cost_usd > limits.max_cost_per_ticket:
            return f"Cost limit reached: ${self.cost_usd:.4f} of ${limits.max_cost_per_ticket:.4f}."
        return None


class Ending(StrictModel):
    """How a ticket ends once its internal note is through the action gate."""

    kind: TicketOutcomeKind
    queue: str | None = None
    note: str


class PausedTicket(StrictModel):
    """A ticket waiting on an approval request, with everything needed to resume it.

    Either the Resolution step is paused on an action (``state`` is set), or the held
    action is the final internal note (``ending`` is set). An escalation is final at
    once, so ``ended`` is True when only its note is still waiting.
    """

    trace_id: str
    request_id: str
    ticket: Ticket
    triage: TriageResult | None
    pending: ProposedAction
    actions: list[ActionRecord]
    budget: Budget
    state: ResolutionState | None = None
    ending: Ending | None = None
    ended: bool = False
