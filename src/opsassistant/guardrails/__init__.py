"""Intake guardrails: run before any LLM call. Redact the ticket and raise risk flags."""

from __future__ import annotations

from dataclasses import dataclass

from opsassistant.guardrails.injection import looks_like_injection
from opsassistant.guardrails.pii import redact
from opsassistant.models import RiskFlag, Ticket


@dataclass(frozen=True)
class GuardedTicket:
    ticket: Ticket
    """The redacted ticket. Only this version reaches an LLM or the audit log."""
    flags: frozenset[RiskFlag]


def guard(ticket: Ticket) -> GuardedTicket:
    flags: set[RiskFlag] = set()
    raw = f"{ticket.subject}\n{ticket.body}"
    if looks_like_injection(raw):
        flags.add(RiskFlag.injection)
    subject = redact(ticket.subject)
    body = redact(ticket.body)
    if subject.found_secret or body.found_secret:
        flags.add(RiskFlag.secret)
    redacted = ticket.model_copy(update={"subject": subject.text, "body": body.text})
    return GuardedTicket(ticket=redacted, flags=frozenset(flags))
