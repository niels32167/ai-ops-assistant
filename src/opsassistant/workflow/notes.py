"""The internal notes the assistant leaves for analysts.

Every note states the triage and, for every action on the ticket, the action-gate
decision, the rule that fired and the result.
"""

from __future__ import annotations

import json

from opsassistant.models import ActionRecord, TicketGateDecision, TriageResult

REASON = "Reason: "
"""Starts the line of an escalation note that says why the ticket was escalated."""
TRIAGE = "Triage: "
"""Starts the triage line, which follows the reason on an escalation note."""


def _triage_line(triage: TriageResult | None) -> str:
    if triage is None:
        return f"{TRIAGE}not available."
    return (
        f"{TRIAGE}{triage.category.value}, {triage.priority.value}, "
        f"triage confidence {triage.confidence:.2f}."
    )


def _action_lines(actions: list[ActionRecord]) -> list[str]:
    if not actions:
        return []
    lines = ["Actions:"]
    for record in actions:
        action, decision = record.action, record.decision
        line = (
            f"- {action.tool} {json.dumps(action.args)}: "
            f"{decision.outcome.value} (rule {decision.rule_id}"
            f"{', capped by mode' if decision.capped_by_mode else ''})"
        )
        if record.result is not None:
            status = "ok" if record.result.ok else "failed"
            line += f" -> {status} {json.dumps(record.result.output)}"
        lines.append(line)
    return lines


def hand_back_note(
    triage: TriageResult, note: str, cited_chunk_ids: list[str], actions: list[ActionRecord]
) -> str:
    cited = ", ".join(cited_chunk_ids) or "none"
    lines = [_triage_line(triage), note, *_action_lines(actions)]
    lines.append(f"Cited runbook sections: {cited}.")
    return "\n".join(lines)


def ticket_gate_escalation_note(triage: TriageResult, decision: TicketGateDecision) -> str:
    return "\n".join(
        [
            f"Escalated to {decision.queue} (ticket gate rule {decision.rule_id}).",
            f"{REASON}{decision.explanation}",
            _triage_line(triage),
        ]
    )


def escalation_note(
    triage: TriageResult | None, queue: str, reason: str, actions: list[ActionRecord]
) -> str:
    return "\n".join(
        [
            f"Escalated to {queue}.",
            f"{REASON}{reason}",
            _triage_line(triage),
            *_action_lines(actions),
        ]
    )


def escalation_reason(note: str) -> str | None:
    """The reason on an escalation note, without its label; None if it has none.

    A reason can run over several lines, up to the triage line that follows it.
    """
    lines = note.splitlines()
    for start, line in enumerate(lines):
        if line.startswith(REASON):
            reason = [line.removeprefix(REASON)]
            for more in lines[start + 1 :]:
                if more.startswith(TRIAGE):
                    break
                reason.append(more)
            return "\n".join(reason)
    return None
