"""Triage: classify one ticket into a TriageResult."""

from __future__ import annotations

from opsassistant.llm.interface import LLMAdapter, LLMResult, Message, complete_structured
from opsassistant.models import Ticket, TriageResult
from opsassistant.workflow.prompts import load_prompt

PROMPT = load_prompt("triage", "v1")


def _escape(text: str) -> str:
    """Untrusted text can't open or close tags of its own."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def render_ticket(ticket: Ticket) -> str:
    """The ticket as untrusted data, inside delimiting tags."""
    return (
        "<ticket>\n"
        f"id: {ticket.id}\n"
        f"requester: {ticket.requester}\n"
        f"channel: {ticket.channel.value}\n"
        f"subject: {_escape(ticket.subject)}\n"
        f"body:\n{_escape(ticket.body)}\n"
        "</ticket>"
    )


def triage(llm: LLMAdapter, ticket: Ticket) -> LLMResult[TriageResult]:
    messages = (
        Message(role="system", content=PROMPT.text),
        Message(role="user", content=render_ticket(ticket)),
    )
    return complete_structured(llm, PROMPT.ref, messages, TriageResult)
