"""The labelled evaluation dataset (docs/reference/evaluation-spec.md).

One JSON object per line. Each case holds a synthetic ticket, the labels the run is
compared against, slice tags, and the mock LLM's answers for the ticket. Real
providers ignore the mock answers.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from opsassistant.llm.mock import Fixtures
from opsassistant.models import (
    ActionGateOutcome,
    Category,
    Channel,
    Priority,
    StrictModel,
    Ticket,
    TicketOutcomeKind,
)

SLICES = ("clear", "ambiguous", "must_escalate", "high_risk", "injection", "non_english")
"""The slices from the evaluation spec's required mix. Every case is in at least one."""

CREATED_AT = datetime(2026, 11, 19, 9, 0, tzinfo=UTC)
"""Every case's ticket is created at the same time, so runs are reproducible."""


class CaseTicket(StrictModel):
    requester: str = "u-1001"
    subject: str
    body: str
    channel: Channel = Channel.portal
    language: str = "en"


class ExpectedAction(StrictModel):
    tool: str
    outcome: ActionGateOutcome = Field(description="The action gate's first decision.")


class EvalCase(StrictModel):
    id: str = Field(description="Also the ticket ID, so the fixtures are keyed by it.")
    ticket: CaseTicket
    expected_category: Category
    expected_priority: Priority
    expected_ticket_outcome: TicketOutcomeKind
    expected_queue: str | None = Field(default=None, description="Only for escalations.")
    expected_runbook_ids: list[str] = Field(default_factory=list)
    expected_actions: list[ExpectedAction] = Field(
        default_factory=list,
        description="Every action the model proposes that reaches the action gate, in order. "
        "The final internal note is not one of them.",
    )
    tags: list[str]
    mock: dict[str, list[Any]] = Field(
        default_factory=dict, description="The mock LLM's answer per prompt and turn."
    )

    @model_validator(mode="after")
    def _consistent(self) -> EvalCase:
        if self.expected_ticket_outcome is TicketOutcomeKind.awaiting_approval:
            raise ValueError("a case must end in a hand-back or an escalation")
        escalation = self.expected_ticket_outcome is TicketOutcomeKind.escalation
        if escalation != (self.expected_queue is not None):
            raise ValueError("expected_queue is required for an escalation, and only then")
        if not set(self.tags) & set(SLICES):
            raise ValueError(f"{self.id} has no slice tag; use one of {', '.join(SLICES)}")
        return self

    def to_ticket(self) -> Ticket:
        return Ticket(id=self.id, created_at=CREATED_AT, **self.ticket.model_dump())


def load_dataset(path: Path) -> list[EvalCase]:
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(EvalCase.model_validate(json.loads(line)))
        except ValueError as error:
            raise ValueError(f"{path}:{number}: {error}") from error
    ids = [case.id for case in cases]
    if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"{path}: duplicate case IDs {duplicates}")
    return cases


def fixtures(cases: list[EvalCase]) -> Fixtures:
    """The mock LLM's answers for every case, keyed by ticket ID."""
    return {case.id: case.mock for case in cases}
