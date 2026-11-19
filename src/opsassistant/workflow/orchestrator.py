"""The orchestrator runs the fixed workflow for one ticket:

guardrails -> triage -> ticket gate -> Resolution step loop -> internal note.

In each loop turn a proposed action is validated, dry-run if it is a write, judged by
the action gate, and then executed, held as an approval request, or fed back to the
model as a denial. An approval request pauses the ticket: its state goes to the state
store and the loop resumes when the request is answered or times out.

The final internal note goes through post_ticket_comment and the action gate like any
other action; there is no side channel to the ticket system.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.audit.trace import Trace
from opsassistant.clock import Clock
from opsassistant.config import Limits
from opsassistant.guardrails import guard
from opsassistant.llm.interface import InvalidModelOutputError, LLMAdapter, LLMUnavailableError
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
from opsassistant.state.store import StateStore
from opsassistant.tools.registry import (
    POST_TICKET_COMMENT,
    ToolContext,
    ToolError,
    ToolRegistry,
)
from opsassistant.tools.simulated_env import SimulatedEstate
from opsassistant.workflow import notes
from opsassistant.workflow.resolution import (
    Budget,
    Ending,
    EscalationRequest,
    HandBack,
    PausedTicket,
    ProposeAction,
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
    store: StateStore
    limits: Limits


@dataclass
class ActionStep:
    """What happened to one proposed action."""

    feedback: dict[str, Any]
    """What goes back to the model on its next turn."""
    approval: ApprovalRequest | None = None
    """Set when the action is held for a human; the ticket pauses."""
    failure: str | None = None
    """Set when a write failed during execution; the ticket stops and is escalated."""


@dataclass
class TicketRun:
    """Everything one run of the workflow knows about its ticket."""

    trace: Trace
    ticket: Ticket
    context: ToolContext
    triage: TriageResult | None = None
    actions: list[ActionRecord] = field(default_factory=list)
    budget: Budget = field(default_factory=Budget)

    def summary(self) -> str:
        body = self.ticket.body if len(self.ticket.body) <= 200 else self.ticket.body[:200] + "..."
        return f"{self.ticket.subject}\n{body}"


def _human(approver: str) -> str:
    return f"human:{approver}"


def _describe_llm_error(error: InvalidModelOutputError | LLMUnavailableError) -> str:
    if isinstance(error, InvalidModelOutputError):
        return f"The model returned invalid output twice for {error.prompt.id}."
    return f"The LLM provider was unavailable after retries: {error}"


class Orchestrator:
    def __init__(self, deps: Collaborators) -> None:
        self._deps = deps

    # Starting a ticket

    def run(self, raw_ticket: Ticket) -> TicketOutcome:
        deps = self._deps
        deps.estate.add_ticket(raw_ticket)
        guarded = guard(raw_ticket)
        # From here on only the redacted ticket is used.
        ticket = guarded.ticket
        trace = Trace(deps.audit_log, deps.clock, deps.policy.mode, ticket.id)
        trace.record(
            AuditStep.intake,
            {
                "ticket": ticket.model_dump(mode="json"),
                "flags": sorted(flag.value for flag in guarded.flags),
            },
        )

        run = self._ticket_run(trace, ticket)
        try:
            triaged = triage(deps.llm, ticket, deps.clock.sleep)
        except (InvalidModelOutputError, LLMUnavailableError) as error:
            return self._stop(run, _describe_llm_error(error))
        trace.record_llm(AuditStep.triage, triaged)
        run.triage = triaged.value
        run.budget = run.budget.plus(triaged.usage)

        gate_decision = ticket_gate.decide(run.triage, guarded.flags, deps.policy.ticket_gate)
        trace.record(AuditStep.ticket_gate, gate_decision.model_dump(mode="json"))
        if gate_decision.outcome is TicketGateOutcome.escalation:
            note = notes.ticket_gate_escalation_note(run.triage, gate_decision)
            return self._finish(run, TicketOutcomeKind.escalation, note, gate_decision.queue)

        return self._resolution_loop(run, ResolutionState(ticket=ticket, triage=run.triage))

    # Answering an approval request. The caller has checked who may answer.

    def approve(self, request: ApprovalRequest, approver: str) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.approved, approver)
        action = paused.pending.to_proposed_action()
        try:
            tool, args = self._deps.tools.validate(action, run.context)
        except ToolError as error:
            feedback: dict[str, Any] = {"tool": action.tool, "error": str(error)}
        else:
            result = tool.execute(args, run.context)
            self._record_execution(run, action, result.model_dump(mode="json"))
            run.actions[-1] = run.actions[-1].model_copy(
                update={"result": result, "approver": _human(approver)}
            )
            if not result.ok and tool.is_write:
                self._deps.store.drop_paused(paused.request_id)
                return self._stop(run, self._write_failure(action, result.output))
            feedback = {"tool": action.tool, "ok": result.ok, "output": result.output}
        return self._continue(run, paused, feedback)

    def reject(self, request: ApprovalRequest, approver: str, reason: str) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.rejected, approver, reason=reason)
        feedback = {"tool": paused.pending.tool, "rejected": True, "reason": reason}
        return self._continue(run, paused, feedback)

    def edit(self, request: ApprovalRequest, approver: str, args: dict[str, Any]) -> TicketOutcome:
        """The edited action is gated again. Unless it is denied, the edit is the approval."""
        paused, run = self._resume(request, ApprovalStatus.edited, approver, edited_args=args)
        action = paused.pending.to_proposed_action().model_copy(update={"args": args})
        step = self._run_action(run, action, approved_by=approver)
        if step.failure is not None:
            self._deps.store.drop_paused(paused.request_id)
            return self._stop(run, step.failure)
        feedback = {"edited_by_approver": True, "args": args, **step.feedback}
        return self._continue(run, paused, feedback)

    def time_out(self, request: ApprovalRequest) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.timed_out, approver=None)
        self._deps.store.drop_paused(request.id)
        queue = self._deps.policy.ticket_gate.default_queue
        minutes = self._deps.policy.approval.timeout_minutes
        reason = (
            f"Approval request {request.id} for {request.action.tool} timed out "
            f"after {minutes} minutes."
        )
        if paused.ending is not None:
            # The held action was the final note itself. End without another note,
            # so a timeout can't start a chain of new approval requests.
            ending = Ending(
                kind=TicketOutcomeKind.escalation,
                queue=queue,
                note=f"{paused.ending.note}\n{reason}",
            )
            return self._complete(run, ending)
        note = notes.escalation_note(run.triage, queue, reason, run.actions)
        return self._finish(run, TicketOutcomeKind.escalation, note, queue)

    def _resume(
        self,
        request: ApprovalRequest,
        status: ApprovalStatus,
        approver: str | None,
        reason: str | None = None,
        edited_args: dict[str, Any] | None = None,
    ) -> tuple[PausedTicket, TicketRun]:
        deps = self._deps
        paused = deps.store.paused(request.id)
        if paused is None:
            raise LookupError(f"no paused ticket waits on {request.id}")
        answered = request.model_copy(
            update={
                "status": status,
                "approver": _human(approver) if approver else None,
                "reason": reason,
                "edited_args": edited_args,
            }
        )
        deps.store.save_approval(answered)
        trace = Trace(
            deps.audit_log, deps.clock, deps.policy.mode, request.ticket_id, paused.trace_id
        )
        payload: dict[str, Any] = {"request_id": request.id, "status": status.value}
        if reason is not None:
            payload["reason"] = reason
        if edited_args is not None:
            payload["edited_args"] = edited_args
        trace.record(AuditStep.approval, payload, actor=_human(approver) if approver else "system")
        run = self._ticket_run(trace, paused.state.ticket)
        run.triage = paused.state.triage
        run.actions = list(paused.actions)
        run.budget = paused.budget
        return paused, run

    def _continue(
        self, run: TicketRun, paused: PausedTicket, feedback: dict[str, Any]
    ) -> TicketOutcome:
        self._deps.store.drop_paused(paused.request_id)
        if paused.ending is not None:
            return self._complete(run, paused.ending)
        state = paused.state.with_turn(Turn(proposal=paused.pending, feedback=feedback))
        return self._resolution_loop(run, state)

    # The Resolution step loop

    def _ticket_run(self, trace: Trace, ticket: Ticket) -> TicketRun:
        deps = self._deps
        return TicketRun(
            trace=trace,
            ticket=ticket,
            context=ToolContext(estate=deps.estate, clock=deps.clock, current_ticket_id=ticket.id),
        )

    def _resolution_loop(self, run: TicketRun, state: ResolutionState) -> TicketOutcome:
        deps = self._deps
        limits = deps.limits
        while True:
            if run.budget.steps >= limits.max_steps:
                return self._stop(
                    run, f"Step limit reached: {limits.max_steps} Resolution step turns."
                )
            try:
                resolved = resolve(deps.llm, state, deps.tools.specs(), deps.clock.sleep)
            except (InvalidModelOutputError, LLMUnavailableError) as error:
                return self._stop(run, _describe_llm_error(error))
            run.trace.record_llm(AuditStep.proposal, resolved)
            run.budget = run.budget.plus(resolved.usage, steps=1)
            if run.budget.tokens > limits.max_tokens_per_ticket:
                return self._stop(
                    run,
                    f"Token limit reached: {run.budget.tokens} of {limits.max_tokens_per_ticket}.",
                )
            if run.budget.cost_usd > limits.max_cost_per_ticket:
                return self._stop(
                    run,
                    f"Cost limit reached: ${run.budget.cost_usd:.4f} "
                    f"of ${limits.max_cost_per_ticket:.4f}.",
                )
            decision = resolved.value.root

            if isinstance(decision, HandBack):
                note = notes.hand_back_note(
                    state.triage, decision.note, decision.cited_chunk_ids, run.actions
                )
                return self._finish(run, TicketOutcomeKind.hand_back, note)

            if isinstance(decision, EscalationRequest):
                queue = deps.policy.ticket_gate.default_queue
                reason = f"The Resolution step asked for an escalation: {decision.reason}"
                note = notes.escalation_note(state.triage, queue, reason, run.actions)
                return self._finish(run, TicketOutcomeKind.escalation, note, queue)

            step = self._run_action(run, decision.to_proposed_action())
            if step.failure is not None:
                return self._stop(run, step.failure)
            if step.approval is not None:
                return self._pause(run, state, decision, step.approval)
            state = state.with_turn(Turn(proposal=decision, feedback=step.feedback))

    def _pause(
        self,
        run: TicketRun,
        state: ResolutionState,
        pending: ProposeAction,
        request: ApprovalRequest,
        ending: Ending | None = None,
    ) -> TicketOutcome:
        store = self._deps.store
        store.save_approval(request)
        store.save_paused(
            PausedTicket(
                trace_id=run.trace.trace_id,
                request_id=request.id,
                state=state,
                pending=pending,
                actions=run.actions,
                budget=run.budget,
                ending=ending,
            )
        )
        return self._save(
            TicketOutcome(
                ticket_id=run.ticket.id,
                outcome=TicketOutcomeKind.awaiting_approval,
                internal_note=f"Paused: {pending.tool} waits on approval request {request.id}.",
                actions=list(run.actions),
            )
        )

    def _run_action(
        self, run: TicketRun, action: ProposedAction, approved_by: str | None = None
    ) -> ActionStep:
        """Validate, dry-run, gate, then execute, hold for approval, or deny one action.

        Validation and dry-run failures go back to the model as tool errors and never
        reach the action gate. ``approved_by`` is set for an approver's edit: if the gate
        asks for an approval request, the edit already is that approval.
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
        decision = action_gate.decide(
            action, tool.risk, target, deps.policy.mode, deps.policy.action_gate
        )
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
            run.actions.append(ActionRecord(action=action, decision=decision))
            if decision.capped_by_mode:
                # Shadow mode: the write is not executed. The model gets the dry-run
                # back so it can carry on as it would have.
                return ActionStep(
                    feedback={
                        "tool": action.tool,
                        "executed": False,
                        "mode": deps.policy.mode.value,
                        "would_be": decision.rule_outcome.value,
                        "dry_run": dry_run,
                    }
                )
            return ActionStep(
                feedback={
                    "tool": action.tool,
                    "denied": True,
                    "rule_id": decision.rule_id,
                    "explanation": decision.explanation,
                }
            )

        if decision.outcome is ActionGateOutcome.approval_request and approved_by is None:
            run.actions.append(ActionRecord(action=action, decision=decision))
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
            return ActionStep(feedback={}, approval=request)

        result = tool.execute(args, run.context)
        self._record_execution(run, action, result.model_dump(mode="json"))
        approver = _human(approved_by) if approved_by else None
        run.actions.append(
            ActionRecord(action=action, decision=decision, result=result, approver=approver)
        )
        feedback = {"tool": action.tool, "ok": result.ok, "output": result.output}
        if not result.ok and tool.is_write:
            # A failed change is never retried automatically.
            return ActionStep(feedback=feedback, failure=self._write_failure(action, result.output))
        return ActionStep(feedback=feedback)

    @staticmethod
    def _write_failure(action: ProposedAction, output: dict[str, Any]) -> str:
        return f"{action.tool} failed during execution and was not retried. Tool output: {output}"

    def _record_execution(
        self, run: TicketRun, action: ProposedAction, result: dict[str, Any]
    ) -> None:
        run.trace.record(
            AuditStep.tool,
            {"tool": action.tool, "args": action.args, "executed": True, "result": result},
        )

    # Ending a ticket

    def _stop(self, run: TicketRun, reason: str) -> TicketOutcome:
        """An error or a limit stops the ticket: escalate it with what was done so far."""
        run.trace.record(AuditStep.error, {"error": reason})
        queue = self._deps.policy.ticket_gate.default_queue
        note = notes.escalation_note(run.triage, queue, reason, run.actions)
        return self._finish(run, TicketOutcomeKind.escalation, note, queue)

    def _finish(
        self, run: TicketRun, kind: TicketOutcomeKind, note: str, queue: str | None = None
    ) -> TicketOutcome:
        """Post the internal note through the action gate, then end the ticket.

        If the gate holds the note for approval (suggest mode), the ticket pauses and
        ends once the request is answered.
        """
        ending = Ending(kind=kind, queue=queue, note=note)
        note_action = ProposeAction(
            kind="action",
            tool=POST_TICKET_COMMENT.name,
            args={"ticket_id": run.ticket.id, "text": note, "visibility": "internal"},
            reason="Internal note for analysts.",
        )
        step = self._run_action(run, note_action.to_proposed_action())
        if step.approval is not None:
            if run.triage is None:
                # Without a triage result there is no state to resume; end unposted.
                return self._complete(run, ending)
            state = ResolutionState(ticket=run.ticket, triage=run.triage)
            return self._pause(run, state, note_action, step.approval, ending)
        return self._complete(run, ending)

    def _complete(self, run: TicketRun, ending: Ending) -> TicketOutcome:
        outcome = TicketOutcome(
            ticket_id=run.ticket.id,
            outcome=ending.kind,
            queue=ending.queue,
            internal_note=ending.note,
            actions=list(run.actions),
        )
        run.trace.record(AuditStep.outcome, outcome.model_dump(mode="json"))
        return self._save(outcome)

    def _save(self, outcome: TicketOutcome) -> TicketOutcome:
        self._deps.store.save_outcome(outcome)
        return outcome
