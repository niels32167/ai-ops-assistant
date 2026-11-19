"""The action pipeline: what happens to one proposed action.

validate -> dry-run (writes) -> action gate -> execute, hold for approval, or deny.

Validation and dry-run failures go back to the model as tool errors and never reach
the action gate. Every action passes the gate, including one a human approved or
edited, so the mode and the deny-list always have the last word.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from opsassistant.audit.trace import Trace
from opsassistant.clock import Clock
from opsassistant.models import (
    ActionGateOutcome,
    ActionRecord,
    ApprovalRequest,
    ApprovalStatus,
    AuditStep,
    ProposedAction,
    Ticket,
    TriageResult,
)
from opsassistant.policy import action_gate
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import ToolContext, ToolError, ToolRegistry
from opsassistant.workflow.paused import Budget


def human(approver: str) -> str:
    """The audit actor for a person."""
    return f"human:{approver}"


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


@dataclass
class ActionStep:
    """What happened to one proposed action."""

    feedback: dict[str, Any]
    """What goes back to the model on its next turn."""
    approval: ApprovalRequest | None = None
    """Set when the action is held for a human; the ticket pauses."""
    failure: str | None = None
    """Set when a write failed during execution; the ticket stops and is escalated."""


class ActionRunner:
    def __init__(self, tools: ToolRegistry, policy: PolicyConfig, clock: Clock) -> None:
        self._tools = tools
        self._policy = policy
        self._clock = clock

    def run(
        self, run: TicketRun, action: ProposedAction, approved_by: str | None = None
    ) -> ActionStep:
        """``approved_by`` is set when an approver approved or edited this action: if the
        gate asks for an approval request, that approval already exists."""
        dry_run: dict[str, Any] = {}
        try:
            tool, args = self._tools.validate(action, run.context)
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
            action, tool.risk, target, self._policy.mode, self._policy.action_gate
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
                        "mode": self._policy.mode.value,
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
                created_at=self._clock.now(),
                status=ApprovalStatus.pending,
            )
            run.trace.record(AuditStep.approval, {"request": request.model_dump(mode="json")})
            return ActionStep(feedback={}, approval=request)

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
        run.actions.append(
            ActionRecord(
                action=action,
                decision=decision,
                result=result,
                approver=human(approved_by) if approved_by else None,
            )
        )
        feedback = {"tool": action.tool, "ok": result.ok, "output": result.output}
        if not result.ok and tool.is_write:
            # A failed change is never retried automatically.
            return ActionStep(
                feedback=feedback,
                failure=(
                    f"{action.tool} failed during execution and was not retried. "
                    f"Tool output: {result.output}"
                ),
            )
        return ActionStep(feedback=feedback)
