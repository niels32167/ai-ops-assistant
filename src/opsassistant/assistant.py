"""The Assistant facade: the single public interface for the CLI, the eval runner and tests."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from opsassistant.audit.log import AuditLog
from opsassistant.clock import Clock
from opsassistant.config import Limits
from opsassistant.knowledge.retriever import KnowledgeBase
from opsassistant.llm.interface import LLMAdapter
from opsassistant.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditEvent,
    Ticket,
    TicketOutcome,
)
from opsassistant.policy.config import PolicyConfig
from opsassistant.state.store import StateStore
from opsassistant.tools.registry import ToolRegistry, default_registry
from opsassistant.tools.simulated_env import Comment, SimulatedEstate
from opsassistant.workflow.orchestrator import Collaborators, Orchestrator


class ApprovalRefusedError(Exception):
    """An answer to an approval request that the rules don't accept. The request is unchanged."""


class Assistant:
    def __init__(
        self,
        *,
        llm: LLMAdapter,
        estate: SimulatedEstate,
        policy: PolicyConfig,
        audit_log: AuditLog,
        clock: Clock,
        store: StateStore,
        knowledge: KnowledgeBase,
        limits: Limits | None = None,
        tools: ToolRegistry | None = None,
    ) -> None:
        self._estate = estate
        self._policy = policy
        self._audit_log = audit_log
        self._clock = clock
        self._store = store
        self._orchestrator = Orchestrator(
            Collaborators(
                llm=llm,
                estate=estate,
                policy=policy,
                audit_log=audit_log,
                clock=clock,
                tools=tools or default_registry(),
                store=store,
                limits=limits or Limits(),
                knowledge=knowledge,
            )
        )

    # Tickets

    def process(self, ticket: Ticket) -> TicketOutcome:
        """Take one ticket through the workflow to a hand-back, an escalation or a pause."""
        return self._orchestrator.run(ticket)

    def outcome(self, ticket_id: str) -> TicketOutcome | None:
        return self._store.outcome(ticket_id)

    def comments(self, ticket_id: str) -> tuple[Comment, ...]:
        return self._estate.comments(ticket_id)

    def audit_trail(self, ticket_id: str) -> list[AuditEvent]:
        return self._audit_log.trail(ticket_id)

    # Approval requests

    def pending_approvals(self) -> list[ApprovalRequest]:
        return [r for r in self._store.approvals() if r.status is ApprovalStatus.pending]

    def approval(self, request_id: str) -> ApprovalRequest:
        request = self._store.approval(request_id)
        if request is None:
            raise KeyError(request_id)
        return request

    def approve(self, request_id: str, approver: str) -> TicketOutcome:
        request = self._answerable(request_id, approver)
        return self._orchestrator.approve(request, approver)

    def reject(self, request_id: str, approver: str, reason: str) -> TicketOutcome:
        if not reason.strip():
            raise ApprovalRefusedError("a rejection needs a reason")
        request = self._answerable(request_id, approver)
        return self._orchestrator.reject(request, approver, reason.strip())

    def edit(self, request_id: str, approver: str, args: dict[str, Any]) -> TicketOutcome:
        request = self._answerable(request_id, approver)
        return self._orchestrator.edit(request, approver, args)

    def expire_approvals(self, now: datetime | None = None) -> list[TicketOutcome]:
        """Escalate every ticket whose approval request has waited past the timeout."""
        now = now or self._clock.now()
        return [
            self._orchestrator.time_out(request)
            for request in self.pending_approvals()
            if now >= self._deadline(request)
        ]

    def _deadline(self, request: ApprovalRequest) -> datetime:
        return request.created_at + timedelta(minutes=self._policy.approval.timeout_minutes)

    def _answerable(self, request_id: str, approver: str) -> ApprovalRequest:
        request = self._store.approval(request_id)
        if request is None:
            raise ApprovalRefusedError(f"unknown approval request {request_id}")
        if request.status is not ApprovalStatus.pending:
            raise ApprovalRefusedError(f"{request_id} is already {request.status.value}")
        if self._clock.now() >= self._deadline(request):
            raise ApprovalRefusedError(f"{request_id} has timed out")
        if approver == request.requester:
            raise ApprovalRefusedError(
                f"{approver} raised ticket {request.ticket_id} and can't approve its actions"
            )
        if approver not in self._policy.approval.approvers:
            raise ApprovalRefusedError(f"{approver} does not have the approver role")
        return request
