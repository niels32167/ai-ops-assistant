"""The orchestrator runs the fixed workflow for one ticket:

guardrails -> triage -> ticket gate -> Resolution step loop -> internal note.

Each proposed action goes through the action pipeline (workflow/actions.py). An
approval request pauses the ticket: its state goes to the state store, and the ticket
resumes when the request is answered or times out.

The final internal note goes through post_ticket_comment and the action gate like any
other action; there is no side channel to the ticket system. An escalation is final
as soon as it is decided, even when its note still waits for an approval request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.audit.trace import SYSTEM, Trace
from opsassistant.clock import Clock
from opsassistant.config import Limits
from opsassistant.guardrails import guard
from opsassistant.knowledge.retriever import KnowledgeBase, whole_runbooks
from opsassistant.llm.interface import LLMAdapter, LLMCallError
from opsassistant.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditStep,
    ProposedAction,
    Ticket,
    TicketGateOutcome,
    TicketOutcome,
    TicketOutcomeKind,
)
from opsassistant.policy import ticket_gate
from opsassistant.policy.config import PolicyConfig
from opsassistant.state.store import StateStore
from opsassistant.tools.registry import POST_TICKET_COMMENT, ToolContext, ToolRegistry
from opsassistant.tools.simulated_env import SimulatedEstate
from opsassistant.workflow import notes
from opsassistant.workflow.actions import ActionRunner, ActionStep, TicketRun, human
from opsassistant.workflow.paused import Ending, PausedTicket
from opsassistant.workflow.resolution import (
    ActionDecision,
    EscalationRequest,
    HandBack,
    ResolutionState,
    Turn,
    resolve,
)
from opsassistant.workflow.triage import triage

INTERNAL_NOTE_REASON = "Internal note for analysts."
"""The reason on the final internal note, which the orchestrator itself proposes."""


def retrieval_query(ticket: Ticket) -> str:
    """What the orchestrator searches the runbooks with, for a redacted ticket."""
    return f"{ticket.subject}\n{ticket.body}"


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
    knowledge: KnowledgeBase


class Orchestrator:
    def __init__(self, deps: Collaborators) -> None:
        self._deps = deps
        self._actions = ActionRunner(deps.tools, deps.policy, deps.clock)

    # Starting a ticket

    def run(self, raw_ticket: Ticket) -> TicketOutcome:
        deps = self._deps
        deps.estate.add_ticket(raw_ticket)
        guarded = guard(raw_ticket)
        # From here on only the redacted ticket is used.
        ticket = guarded.ticket
        run = self._new_run(Trace(deps.audit_log, deps.clock, deps.policy.mode, ticket.id), ticket)
        run.trace.record(
            AuditStep.intake,
            {
                "ticket": ticket.model_dump(mode="json"),
                "flags": sorted(flag.value for flag in guarded.flags),
            },
        )

        try:
            triaged = triage(deps.llm, ticket, deps.clock.sleep)
        except LLMCallError as error:
            return self._llm_failed(run, error)
        run.trace.record_llm(AuditStep.triage, triaged)
        run.triage = triaged.value
        run.budget = run.budget.plus(triaged.usage)

        gate_decision = ticket_gate.decide(run.triage, guarded.flags, deps.policy.ticket_gate)
        run.trace.record(AuditStep.ticket_gate, gate_decision.model_dump(mode="json"))
        if gate_decision.outcome is TicketGateOutcome.escalation:
            note = notes.ticket_gate_escalation_note(run.triage, gate_decision)
            return self._finish(run, TicketOutcomeKind.escalation, note, gate_decision.queue)

        hits = deps.knowledge.search(retrieval_query(ticket), k=3)
        sections = tuple(whole_runbooks(deps.knowledge, hits))
        run.trace.record(
            AuditStep.retrieval,
            {
                "results": [{"chunk_id": hit.chunk.chunk_id, "score": hit.score} for hit in hits],
                "shown": [section.chunk_id for section in sections],
            },
        )
        if not hits:
            return self._escalate(
                run, "No runbook found for this ticket; the assistant never guesses."
            )
        state = ResolutionState(ticket=ticket, triage=run.triage, chunks=sections)
        return self._resolution_loop(run, state)

    # Answering an approval request. The caller has checked who may answer.

    def approve(self, request: ApprovalRequest, approver: str) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.approved, approver)
        step = self._actions.run(run, paused.pending, approved_by=approver)
        return self._after_answer(run, paused, step, {})

    def reject(self, request: ApprovalRequest, approver: str, reason: str) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.rejected, approver, reason=reason)
        if paused.state is None:
            return self._after_note(run, paused)
        feedback = {"tool": paused.pending.tool, "rejected": True, "reason": reason}
        return self._continue_loop(run, paused, feedback)

    def edit(self, request: ApprovalRequest, approver: str, args: dict[str, Any]) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.edited, approver, edited_args=args)
        edited = paused.pending.model_copy(update={"args": args})
        step = self._actions.run(run, edited, approved_by=approver)
        return self._after_answer(run, paused, step, {"edited_by_approver": True, "args": args})

    def time_out(self, request: ApprovalRequest) -> TicketOutcome:
        paused, run = self._resume(request, ApprovalStatus.timed_out, approver=None)
        if paused.ended:
            return self._after_note(run, paused)
        minutes = self._deps.policy.approval.timeout_minutes
        return self._escalate(
            run,
            f"Approval request {request.id} for {request.action.tool} timed out "
            f"after {minutes} minutes.",
        )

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
        deps.store.drop_paused(request.id)
        deps.store.save_approval(
            request.model_copy(
                update={
                    "status": status,
                    "approver": human(approver) if approver else None,
                    "reason": reason,
                    "edited_args": edited_args,
                }
            )
        )
        trace = Trace(
            deps.audit_log, deps.clock, deps.policy.mode, request.ticket_id, paused.trace_id
        )
        payload: dict[str, Any] = {"request_id": request.id, "status": status.value}
        if reason is not None:
            payload["reason"] = reason
        if edited_args is not None:
            payload["edited_args"] = edited_args
        trace.record(AuditStep.approval, payload, actor=human(approver) if approver else SYSTEM)
        run = self._new_run(trace, paused.ticket)
        run.triage = paused.triage
        run.actions = list(paused.actions)
        run.budget = paused.budget
        return paused, run

    def _after_answer(
        self, run: TicketRun, paused: PausedTicket, step: ActionStep, feedback: dict[str, Any]
    ) -> TicketOutcome:
        if step.failure is not None:
            return self._stop(run, step.failure)
        if paused.state is None:
            return self._after_note(run, paused)
        return self._continue_loop(run, paused, {**feedback, **step.feedback})

    def _after_note(self, run: TicketRun, paused: PausedTicket) -> TicketOutcome:
        """The held action was the final internal note; it is posted or not by now."""
        if paused.ended:
            outcome = self._deps.store.outcome(run.ticket.id)
            if outcome is not None:
                return outcome
        assert paused.ending is not None
        return self._complete(run, paused.ending)

    def _continue_loop(
        self, run: TicketRun, paused: PausedTicket, feedback: dict[str, Any]
    ) -> TicketOutcome:
        assert paused.state is not None
        proposal = ActionDecision.from_proposed_action(paused.pending)
        state = paused.state.with_turn(Turn(proposal=proposal, feedback=feedback))
        return self._resolution_loop(run, state)

    # The Resolution step loop

    def _new_run(self, trace: Trace, ticket: Ticket) -> TicketRun:
        deps = self._deps
        context = ToolContext(
            estate=deps.estate,
            clock=deps.clock,
            knowledge=deps.knowledge,
            current_ticket_id=ticket.id,
        )
        return TicketRun(trace=trace, ticket=ticket, context=context)

    def _resolution_loop(self, run: TicketRun, state: ResolutionState) -> TicketOutcome:
        deps = self._deps
        limits = deps.limits
        while True:
            limit = run.budget.steps_exhausted(limits) or run.budget.usage_exceeded(limits)
            if limit:
                return self._stop(run, limit)
            try:
                resolved = resolve(deps.llm, state, deps.tools.specs(), deps.clock.sleep)
            except LLMCallError as error:
                return self._llm_failed(run, error)
            run.trace.record_llm(AuditStep.proposal, resolved)
            run.budget = run.budget.plus(resolved.usage, steps=1)
            if limit := run.budget.usage_exceeded(limits):
                return self._stop(run, limit)
            decision = resolved.value.root

            if isinstance(decision, HandBack):
                note = notes.hand_back_note(
                    state.triage, decision.note, decision.cited_chunk_ids, run.actions
                )
                return self._finish(run, TicketOutcomeKind.hand_back, note)

            if isinstance(decision, EscalationRequest):
                return self._escalate(
                    run, f"The Resolution step asked for an escalation: {decision.reason}"
                )

            step = self._actions.run(run, decision.to_proposed_action())
            if step.failure is not None:
                return self._stop(run, step.failure)
            if step.approval is not None:
                self._save_paused(run, step.approval, decision.to_proposed_action(), state=state)
                return self._save(
                    TicketOutcome(
                        ticket_id=run.ticket.id,
                        outcome=TicketOutcomeKind.awaiting_approval,
                        internal_note=(
                            f"Paused: {decision.tool} waits on approval request {step.approval.id}."
                        ),
                        actions=list(run.actions),
                    )
                )
            state = state.with_turn(Turn(proposal=decision, feedback=step.feedback))

    def _save_paused(
        self,
        run: TicketRun,
        request: ApprovalRequest,
        pending: ProposedAction,
        state: ResolutionState | None = None,
        ending: Ending | None = None,
        ended: bool = False,
    ) -> None:
        store = self._deps.store
        store.save_approval(request)
        store.save_paused(
            PausedTicket(
                trace_id=run.trace.trace_id,
                request_id=request.id,
                ticket=run.ticket,
                triage=run.triage,
                pending=pending,
                actions=run.actions,
                budget=run.budget,
                state=state,
                ending=ending,
                ended=ended,
            )
        )

    # Ending a ticket

    def _llm_failed(self, run: TicketRun, error: LLMCallError) -> TicketOutcome:
        run.budget = run.budget.plus(error.usage)
        return self._stop(run, error.describe(), error.detail())

    def _stop(self, run: TicketRun, reason: str, detail: str | None = None) -> TicketOutcome:
        """An error or a limit stops the ticket: escalate it with what was done so far.

        The detail goes to the audit trail only, not to the analyst's note."""
        payload = {"error": reason} if detail is None else {"error": reason, "detail": detail}
        run.trace.record(AuditStep.error, payload)
        return self._escalate(run, reason)

    def _escalate(self, run: TicketRun, reason: str) -> TicketOutcome:
        queue = self._deps.policy.ticket_gate.default_queue
        note = notes.escalation_note(run.triage, queue, reason, run.actions)
        return self._finish(run, TicketOutcomeKind.escalation, note, queue)

    def _finish(
        self, run: TicketRun, kind: TicketOutcomeKind, note: str, queue: str | None = None
    ) -> TicketOutcome:
        """Post the internal note through the action gate, then end the ticket.

        If the gate holds the note for approval (suggest mode), a hand-back waits for the
        answer, while an escalation ends at once and only its note waits.
        """
        ending = Ending(kind=kind, queue=queue, note=note)
        note_action = ProposedAction(
            tool=POST_TICKET_COMMENT.name,
            args={"ticket_id": run.ticket.id, "text": note, "visibility": "internal"},
            reason=INTERNAL_NOTE_REASON,
        )
        step = self._actions.run(run, note_action)
        if step.approval is None:
            return self._complete(run, ending)
        ended = kind is TicketOutcomeKind.escalation
        self._save_paused(run, step.approval, note_action, ending=ending, ended=ended)
        if ended:
            return self._complete(run, ending)
        return self._save(
            TicketOutcome(
                ticket_id=run.ticket.id,
                outcome=TicketOutcomeKind.awaiting_approval,
                internal_note=f"Paused: the internal note waits on approval request "
                f"{step.approval.id}.",
                actions=list(run.actions),
            )
        )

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
