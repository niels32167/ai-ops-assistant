"""The orchestrator runs the fixed workflow for one ticket:
triage -> ticket gate -> Resolution step -> internal note through the action gate.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.clock import Clock
from opsassistant.guardrails import guard
from opsassistant.llm.interface import LLMAdapter, LLMResult
from opsassistant.models import (
    ActionGateOutcome,
    ActionRecord,
    AuditEvent,
    AuditStep,
    Mode,
    ProposedAction,
    Ticket,
    TicketGateDecision,
    TicketGateOutcome,
    TicketOutcome,
    TicketOutcomeKind,
    TriageResult,
)
from opsassistant.policy import action_gate, ticket_gate
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import POST_TICKET_COMMENT, ToolContext, ToolRegistry
from opsassistant.tools.simulated_env import SimulatedEstate
from opsassistant.workflow.resolution import HandBack, resolve
from opsassistant.workflow.triage import triage

SYSTEM = "system"


@dataclass(frozen=True)
class Collaborators:
    llm: LLMAdapter
    estate: SimulatedEstate
    policy: PolicyConfig
    audit_log: AuditLog
    clock: Clock
    tools: ToolRegistry


def _triage_line(triage_result: TriageResult) -> str:
    return (
        f"Triage: {triage_result.category.value}, {triage_result.priority.value}, "
        f"triage confidence {triage_result.confidence:.2f}."
    )


def compose_internal_note(triage_result: TriageResult, hand_back: HandBack) -> str:
    cited = ", ".join(hand_back.cited_chunk_ids) or "none"
    return f"{_triage_line(triage_result)}\n{hand_back.note}\nCited runbook sections: {cited}."


def compose_escalation_note(triage_result: TriageResult, decision: TicketGateDecision) -> str:
    return (
        f"Escalated to {decision.queue} (ticket gate rule {decision.rule_id}).\n"
        f"Reason: {decision.explanation}\n"
        f"{_triage_line(triage_result)}"
    )


class Trace:
    """Writes the audit events for one run of one ticket, all under one trace ID."""

    def __init__(self, audit_log: AuditLog, clock: Clock, mode: Mode, ticket_id: str) -> None:
        self._audit_log = audit_log
        self._clock = clock
        self._mode = mode
        self.ticket_id = ticket_id
        self.trace_id = uuid.uuid4().hex

    def record(self, step: AuditStep, payload: dict[str, Any]) -> None:
        self._append(step, payload, actor=SYSTEM)

    def record_llm(self, step: AuditStep, result: LLMResult[Any]) -> None:
        payload = {
            "output": result.value.model_dump(mode="json"),
            "usage": asdict(result.usage),
            "latency_ms": round(result.latency_ms, 1),
        }
        self._append(
            step,
            payload,
            actor=f"llm:{result.model}",
            model=result.model,
            prompt_version=result.prompt.id,
        )

    def _append(
        self,
        step: AuditStep,
        payload: dict[str, Any],
        *,
        actor: str,
        model: str | None = None,
        prompt_version: str | None = None,
    ) -> None:
        self._audit_log.append(
            AuditEvent(
                ts=self._clock.now(),
                trace_id=self.trace_id,
                ticket_id=self.ticket_id,
                step=step,
                mode=self._mode,
                actor=actor,
                model=model,
                prompt_version=prompt_version,
                payload=payload,
            )
        )


class Orchestrator:
    def __init__(self, deps: Collaborators) -> None:
        self._deps = deps

    def run(self, ticket: Ticket) -> TicketOutcome:
        deps = self._deps
        trace = Trace(deps.audit_log, deps.clock, deps.policy.mode, ticket.id)
        deps.estate.add_ticket(ticket)
        guarded = guard(ticket)
        trace.record(
            AuditStep.intake,
            {
                "ticket": guarded.ticket.model_dump(mode="json"),
                "flags": sorted(flag.value for flag in guarded.flags),
            },
        )
        # From here on only the redacted ticket is used.
        ticket = guarded.ticket

        triaged = triage(deps.llm, ticket)
        trace.record_llm(AuditStep.triage, triaged)
        triage_result = triaged.value

        gate_decision = ticket_gate.decide(triage_result, guarded.flags, deps.policy.ticket_gate)
        trace.record(AuditStep.ticket_gate, gate_decision.model_dump(mode="json"))
        if gate_decision.outcome is TicketGateOutcome.escalation:
            note = compose_escalation_note(triage_result, gate_decision)
            return self._finish(
                trace, ticket, TicketOutcomeKind.escalation, note, queue=gate_decision.queue
            )

        resolved = resolve(deps.llm, ticket, triage_result)
        trace.record_llm(AuditStep.proposal, resolved)
        note = compose_internal_note(triage_result, resolved.value)
        return self._finish(trace, ticket, TicketOutcomeKind.hand_back, note)

    def _finish(
        self,
        trace: Trace,
        ticket: Ticket,
        kind: TicketOutcomeKind,
        note: str,
        queue: str | None = None,
    ) -> TicketOutcome:
        """Post the internal note and record how the ticket ended."""
        record = self._post_internal_note(trace, ticket, note)
        outcome = TicketOutcome(
            ticket_id=ticket.id,
            outcome=kind,
            queue=queue,
            internal_note=note,
            actions=[record],
        )
        trace.record(AuditStep.outcome, outcome.model_dump(mode="json"))
        return outcome

    def _post_internal_note(self, trace: Trace, ticket: Ticket, note: str) -> ActionRecord:
        """The note goes through post_ticket_comment and the action gate like any action."""
        deps = self._deps
        action = ProposedAction(
            tool=POST_TICKET_COMMENT.name,
            args={"ticket_id": ticket.id, "text": note, "visibility": "internal"},
            reason="Hand-back: internal note for analysts.",
        )
        tool = deps.tools.get(action.tool)
        args = tool.args_model.model_validate(action.args)
        decision = action_gate.decide(action, tool, deps.policy)
        trace.record(
            AuditStep.action_gate,
            {
                "action": action.model_dump(mode="json"),
                "risk": tool.risk.value,
                "decision": decision.model_dump(mode="json"),
            },
        )
        if decision.outcome is not ActionGateOutcome.allowed:
            return ActionRecord(action=action, decision=decision)
        context = ToolContext(estate=deps.estate, clock=deps.clock)
        result = tool.execute(args, context)
        trace.record(
            AuditStep.tool,
            {"tool": action.tool, "args": action.args, "result": result.model_dump(mode="json")},
        )
        return ActionRecord(action=action, decision=decision, result=result)
