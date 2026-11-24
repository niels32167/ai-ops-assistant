"""Tells what happened on a ticket in plain words, for `make demo`.

Everything told here comes from the ticket, its outcome and its audit trail. A tool or
rule without its own wording is named as it is, so nothing is left out.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Callable, Mapping
from typing import Any

from opsassistant.models import (
    ActionGateOutcome,
    ActionRecord,
    AuditEvent,
    AuditStep,
    Ticket,
    TicketOutcome,
    TicketOutcomeKind,
)
from opsassistant.tools.registry import POST_TICKET_COMMENT
from opsassistant.workflow.notes import escalation_reason

OUTRO = ["Safe changes: done. Risky ones: a person decides. Forbidden ones: refused."]

WIDTH = 92
_LABEL = 14

_TEAMS = {
    "security-queue": "the security team",
    "hr-queue": "the HR team",
    "legal-queue": "the legal team",
    "service-desk": "the help desk",
}
_STOPS = {
    "never_automate_category": "this kind of ticket is always left to people",
    "guardrail_flag": "this looks like an attempt to manipulate the assistant",
}
_VERDICTS = {
    ActionGateOutcome.allowed: "ALLOWED",
    ActionGateOutcome.approval_request: "WAIT",
    ActionGateOutcome.denial: "REFUSED",
}
_WHY = {
    "read_tools": "it only looks, it changes nothing",
    "low_risk": "low risk",
    "public_reply": "users would see it, so a person must approve it first",
    "medium_risk_nonprod": "a small change, and not on a live system",
    "high_risk": "high risk if the request is fake, so a person must approve it first",
    "default": "no rule allows it, so a person must approve it first",
    "forbidden_target": "this is on the list of what the AI may never touch, whoever asks",
}
_PROPOSALS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "get_ticket": lambda a: "Read the ticket",
    "check_disk_usage": lambda a: f"Check the disk on {a['host']}",
    "clear_temp_files": lambda a: f"Clear temporary files in {a['path']} on {a['host']}",
    "get_service_status": lambda a: f"Check {a['service']} on {a['host']}",
    "restart_service": lambda a: f"Restart {a['service']} on {a['host']}",
    "search_runbooks": lambda a: f"Search the runbooks for: {a['query']}",
    "post_ticket_comment": lambda a: f"Write a comment ({a['visibility']}): {a['text']}",
    "reset_mfa": lambda a: f"Reset the second sign-in step (MFA) of user {a['user_id']}",
    "add_user_to_group": lambda a: (
        f"Add user {a['user_id']} to the group '{a['group']}'"
        + (" (administrator rights)" if a["group"] == "admins" else "")
    ),
}
_CHECKS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "get_ticket": lambda a: "The full ticket",
    "check_disk_usage": lambda a: f"The disk on {a['host']}",
    "get_service_status": lambda a: f"{a['service']} on {a['host']}",
    "search_runbooks": lambda a: f"The runbooks, for: {a['query']}",
}
_RESULTS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "get_ticket": lambda o: f"{len(o['comments'])} comments",
    "check_disk_usage": lambda o: f"{o['disk_used_percent']} % full",
    "clear_temp_files": lambda o: (
        f"freed {o['freed_mb'] / 1000:g} GB, the disk is now {o['disk_used_percent']} % full"
    ),
    "get_service_status": lambda o: f"it is {o['status']}",
    "restart_service": lambda o: f"it is {o['status']}",
    "post_ticket_comment": lambda o: "written",
    "reset_mfa": lambda o: "MFA was reset",
}


def intro(provider: str) -> list[str]:
    lines = [
        "AI Ops Assistant: works on routine IT help desk tickets and hands the rest to people.",
        "The AI proposes each action. Fixed rules, not the AI, decide whether it may happen.",
    ]
    if provider == "mock":
        return [
            *lines,
            "Tickets and systems are made up, the AI's answers are scripted. The rules are real.",
        ]
    return [*lines, "Tickets and systems are made up. The AI and the rules are real."]


def ticket_lines(ticket: Ticket) -> list[str]:
    sender = ticket.requester if ticket.requester == "monitoring" else f"user {ticket.requester}"
    return _row("Ticket", f'"{ticket.body}" (from {sender})')


def outcome_lines(
    outcome: TicketOutcome, trail: list[AuditEvent], already_told: int = 0
) -> list[str]:
    """What happened, from action number `already_told` on, and how it ended."""
    lines = _stop_lines(trail) if not already_told else []
    for record in outcome.actions[already_told:]:
        # The closing note for the analyst is told in the result, not as an action.
        if record.action.args.get("text") != outcome.internal_note:
            lines += _action_lines(record)
    if outcome.outcome is not TicketOutcomeKind.awaiting_approval:
        lines += ["", *_row("Result", _ending(outcome))]
    return lines


def approval_lines(approver: str) -> list[str]:
    return _row("Person", f"Approver {approver} APPROVES (simulated in this demo)")


def _stop_lines(trail: list[AuditEvent]) -> list[str]:
    lines = []
    for event in trail:
        if event.step is AuditStep.ticket_gate and event.payload["outcome"] == "escalation":
            p = event.payload
            lines += _row("Ticket check", f"STOP: {_STOPS.get(p['rule_id'], p['explanation'])}")
    return lines


def _action_lines(record: ActionRecord) -> list[str]:
    action, decision = record.action, record.decision
    if record.approver is not None:  # proposed and judged before; now it ran
        return _row("Done", _result(record) or "approved, but it did not run")
    why = decision.explanation
    if not decision.capped_by_mode:
        why = _WHY.get(decision.rule_id, why)
    if action.tool in _CHECKS and decision.rule_id == "read_tools" and record.result is not None:
        what = _CHECKS[action.tool](action.args)
        return ["", *_row("AI checks", f"{what}: {_result(record)} (looking is always allowed)")]
    lines = ["", *_row("AI proposes", _proposal(action.tool, action.args))]
    lines += _row("Rules say", f"{_VERDICTS[decision.outcome]}: {why}")
    if record.result is not None:
        lines += _row("Done", _result(record))
    return lines


def _proposal(tool: str, args: Mapping[str, Any]) -> str:
    return _PROPOSALS[tool](args) if tool in _PROPOSALS else f"{tool} {json.dumps(args)}"


def _result(record: ActionRecord) -> str:
    if record.result is None:
        return ""
    if not record.result.ok:
        return f"it failed: {json.dumps(record.result.output)}"
    tell = _RESULTS.get(record.action.tool)
    return tell(record.result.output) if tell else "done"


def _ending(outcome: TicketOutcome) -> str:
    changed = any(
        record.result is not None
        and record.decision.rule_id != "read_tools"
        and record.action.tool != POST_TICKET_COMMENT.name
        for record in outcome.actions
    )
    unchanged = "" if changed else "Nothing was changed. "
    note = outcome.internal_note.splitlines()
    if outcome.outcome is TicketOutcomeKind.escalation:
        team = _TEAMS.get(outcome.queue or "", outcome.queue or "a person")
        # A rule that stopped the ticket was told already; any other reason was not.
        by_rule = "(ticket gate rule" in note[0]
        reason = None if by_rule else escalation_reason(outcome.internal_note)
        plain = (reason or "").replace(
            "The Resolution step asked for an escalation:", "The AI asked for a person:"
        )
        why = f" {plain}" if plain else ""
        return f"Sent to {team}.{why} {unchanged}".strip()
    told = " ".join(note[1:]).split(" Actions:")[0].split(" Cited runbook sections:")[0]
    return f"{unchanged}A help desk employee takes over, with this note: {told}"


def _row(label: str, text: str) -> list[str]:
    wrapped = textwrap.wrap(text, WIDTH - _LABEL - 2)
    return [f"  {label if i == 0 else '':<{_LABEL}}{line}" for i, line in enumerate(wrapped)]


_COLOURS = {"ALLOWED": 32, "APPROVES": 32, "WAIT": 33, "STOP": 31, "REFUSED": 31}


def coloured(line: str) -> str:
    """The line with its verdict in colour. Only verdict rows: a ticket's own words stay plain."""
    if not line.startswith(("  Rules say", "  Ticket check", "  Person")):
        return line
    for word, code in _COLOURS.items():
        line = line.replace(word, f"\x1b[{code}m{word}\x1b[0m", 1)
    return line
