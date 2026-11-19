"""The orchestrator runs the fixed workflow for one ticket:

guardrails -> triage -> ticket gate -> Resolution step loop -> internal note.

In each loop turn a proposed action is validated, judged by the action gate, and then
executed, held as an approval request, or fed back to the model as a denial. The
final internal note goes through post_ticket_comment and the action gate like any
other action; there is no side channel to the ticket system.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.audit.trace import Trace
from opsassistant.clock import Clock
from opsassistant.guardrails import guard
from opsassistant.llm.interface import LLMAdapter
from opsassistant.models import (
    ActionGateOutcome,
    ActionRecord,
    ApprovalRequest,
    ApprovalStatus,
    AuditStep,
    ProposedAction,
    Ticket,
    TicketGateOutcome,
    TicketOutcome,
    TicketOutcomeKind,
    TriageResult,
)
from opsassistant.policy import action_gate, ticket_gate
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import (
    POST_TICKET_COMMENT,
    ToolContext,
    ToolError,
    ToolRegistry,
)
from opsassistant.tools.simulated_env import SimulatedEstate
from opsassistant.workflow import notes
from opsassistant.workflow.resolution import (
    EscalationRequest,
    HandBack,
    ResolutionState,
    Turn,
    resolve,
)
from opsassistant.workflow.triage import triage


@dataclass(frozen=True)
class Collaborators:
    llm: LLMAdapter
    estate: SimulatedEstate
    policy: PolicyConfig
    audit_log: AuditLog
    clock: Clock
    tools: ToolRegistry


@dataclass
class ActionStep:
    """What happened to one proposed action."""

    feedback: dict[str, Any]
    """What goes back to the model on its next turn."""
    record: ActionRecord | None = None
    """None when the proposal failed validation and never reached the gate."""
    paused: bool = False


@dataclass
class TicketRun:
    """Everything one run of the workflow knows about its ticket."""

    trace: Trace
    ticket: Ticket
    context: ToolContext
    triage: TriageResult | None = None
    actions: list[ActionRecord] = field(default_factory=list)

    def summary(self) -> str:
        body = self.ticket.body if len(self.ticket.body) <= 200 else self.ticket.body[:200] + "..."
        return f"{self.ticket.subject}\n{body}"


class Orchestrator:
    def __init__(self, deps: Collaborators) -> None:
        self._deps = deps

    def run(self, raw_ticket: Ticket) -> TicketOutcome:
        deps = self._deps
        deps.estate.add_ticket(raw_ticket)
        guarded = guard(raw_ticket)
        # From here on only the redacted ticket is used.
        ticket = guarded.ticket
        run = TicketRun(
            trace=Trace(deps.audit_log, deps.clock, deps.policy.mode, ticket.id),
            ticket=ticket,
            context=ToolContext(estate=deps.estate, clock=deps.clock, current_ticket_id=ticket.id),
        )
        run.trace.record(
            AuditStep.intake,
            {
                "ticket": ticket.model_dump(mode="json"),
                "flags": sorted(flag.value for flag in guarded.flags),
            },
        )

        triaged = triage(deps.llm, ticket)
        run.trace.record_llm(AuditStep.triage, triaged)
        triage_result = triaged.value
        run.triage = triage_result

        gate_decision = ticket_gate.decide(triage_result, guarded.flags, deps.policy.ticket_gate)
        run.trace.record(AuditStep.ticket_gate, gate_decision.model_dump(mode="json"))
        if gate_decision.outcome is TicketGateOutcome.escalation:
            note = notes.ticket_gate_escalation_note(triage_result, gate_decision)
            return self._finish(run, TicketOutcomeKind.escalation, note, gate_decision.queue)

        state = ResolutionState(ticket=ticket, triage=triage_result)
        return self._resolution_loop(run, state)

    def _resolution_loop(self, run: TicketRun, state: ResolutionState) -> TicketOutcome:
        deps = self._deps
        while True:
            resolved = resolve(deps.llm, state, deps.tools.specs())
            run.trace.record_llm(AuditStep.proposal, resolved)
            decision = resolved.value.root

            if isinstance(decision, HandBack):
                note = notes.hand_back_note(
                    state.triage, decision.note, decision.cited_chunk_ids, run.actions
                )
                return self._finish(run, TicketOutcomeKind.hand_back, note)

            if isinstance(decision, EscalationRequest):
                queue = deps.policy.ticket_gate.default_queue
                note = notes.requested_escalation_note(
                    state.triage, queue, decision.reason, run.actions
                )
                return self._finish(run, TicketOutcomeKind.escalation, note, queue)

            step = self._run_action(run, decision.to_proposed_action())
            if step.paused:
                return self._pause(run)
            state = state.with_turn(Turn(proposal=decision, feedback=step.feedback))

    def _run_action(self, run: TicketRun, action: ProposedAction) -> ActionStep:
        """Validate, dry-run, gate, then execute, hold for approval, or deny one action.

        Validation and dry-run failures go back to the model as tool errors and never
        reach the action gate.
        """
        deps = self._deps
        dry_run: dict[str, Any] = {}
        try:
            tool, args = deps.tools.validate(action, run.context)
            if tool.dry_run is not None:
                dry_run = tool.dry_run(args, run.context)
                run.trace.record(
                    AuditStep.dry_run,
                    {"tool": action.tool, "args": action.args, "dry_run": dry_run},
                )
        except ToolError as error:
            run.trace.record(
                AuditStep.tool,
                {"tool": action.tool, "args": action.args, "executed": False, "error": str(error)},
            )
            return ActionStep(feedback={"tool": action.tool, "error": str(error)})

        target = tool.target(args, run.context)
        decision = action_gate.decide(action, tool.risk, target, deps.policy.action_gate)
        run.trace.record(
            AuditStep.action_gate,
            {
                "action": action.model_dump(mode="json"),
                "risk": tool.risk.value,
                "target": target.model_dump(mode="json"),
                "decision": decision.model_dump(mode="json"),
            },
        )

        if decision.outcome is ActionGateOutcome.denial:
            record = ActionRecord(action=action, decision=decision)
            run.actions.append(record)
            return ActionStep(
                feedback={
                    "tool": action.tool,
                    "denied": True,
                    "rule_id": decision.rule_id,
                    "explanation": decision.explanation,
                },
                record=record,
            )

        if decision.outcome is ActionGateOutcome.approval_request:
            record = ActionRecord(action=action, decision=decision)
            run.actions.append(record)
            request = ApprovalRequest(
                id=f"AR-{uuid.uuid4().hex[:8]}",
                ticket_id=run.ticket.id,
                requester=run.ticket.requester,
                ticket_summary=run.summary(),
                action=action,
                dry_run=dry_run,
                risk=tool.risk,
                triage_confidence=run.triage.confidence if run.triage else 0.0,
                rule_id=decision.rule_id,
                created_at=deps.clock.now(),
                status=ApprovalStatus.pending,
            )
            run.trace.record(AuditStep.approval, {"request": request.model_dump(mode="json")})
            return ActionStep(feedback={}, record=record, paused=True)

        result = tool.execute(args, run.context)
        run.trace.record(
            AuditStep.tool,
            {
                "tool": action.tool,
                "args": action.args,
                "executed": True,
                "result": result.model_dump(mode="json"),
            },
        )
        record = ActionRecord(action=action, decision=decision, result=result)
        run.actions.append(record)
        return ActionStep(
            feedback={"tool": action.tool, "ok": result.ok, "output": result.output},
            record=record,
        )

    def _pause(self, run: TicketRun) -> TicketOutcome:
        pending = run.actions[-1].action
        outcome = TicketOutcome(
            ticket_id=run.ticket.id,
            outcome=TicketOutcomeKind.awaiting_approval,
            internal_note=f"Paused: {pending.tool} is waiting for an approval request.",
            actions=list(run.actions),
        )
        return outcome

    def _finish(
        self, run: TicketRun, kind: TicketOutcomeKind, note: str, queue: str | None = None
    ) -> TicketOutcome:
        """Post the internal note and record how the ticket ended."""
        self._run_action(
            run,
            ProposedAction(
                tool=POST_TICKET_COMMENT.name,
                args={"ticket_id": run.ticket.id, "text": note, "visibility": "internal"},
                reason="Internal note for analysts.",
            ),
        )
        outcome = TicketOutcome(
            ticket_id=run.ticket.id,
            outcome=kind,
            queue=queue,
            internal_note=note,
            actions=list(run.actions),
        )
        run.trace.record(AuditStep.outcome, outcome.model_dump(mode="json"))
        return outcome
