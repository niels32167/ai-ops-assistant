"""Triage: classify one ticket into a TriageResult."""

from __future__ import annotations

from collections.abc import Callable

from opsassistant.llm.interface import LLMAdapter, LLMResult, Message, complete_structured
from opsassistant.models import Ticket, TriageResult
from opsassistant.workflow.prompts import escape_untrusted, load_prompt

PROMPT = load_prompt("triage", "v1")


def render_ticket(ticket: Ticket) -> str:
    """The ticket as untrusted data, inside delimiting tags."""
    return (
        "<ticket>\n"
        f"id: {ticket.id}\n"
        f"requester: {ticket.requester}\n"
        f"channel: {ticket.channel.value}\n"
        f"subject: {escape_untrusted(ticket.subject)}\n"
        f"body:\n{escape_untrusted(ticket.body)}\n"
        "</ticket>"
    )


def triage(
    llm: LLMAdapter, ticket: Ticket, sleep: Callable[[float], None]
) -> LLMResult[TriageResult]:
    messages = (
        Message(role="system", content=PROMPT.text),
        Message(role="user", content=render_ticket(ticket)),
    )
    return complete_structured(
        llm, PROMPT.ref, messages, TriageResult, sleep=sleep, ticket_id=ticket.id
    )
