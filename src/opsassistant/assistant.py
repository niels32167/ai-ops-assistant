"""The Assistant facade: the single public interface for the CLI, the eval runner and tests."""

from __future__ import annotations

from opsassistant.audit.log import AuditLog
from opsassistant.clock import Clock
from opsassistant.llm.interface import LLMAdapter
from opsassistant.models import AuditEvent, Ticket, TicketOutcome
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import ToolRegistry, default_registry
from opsassistant.tools.simulated_env import Comment, SimulatedEstate
from opsassistant.workflow.orchestrator import Collaborators, Orchestrator


class Assistant:
    def __init__(
        self,
        *,
        llm: LLMAdapter,
        estate: SimulatedEstate,
        policy: PolicyConfig,
        audit_log: AuditLog,
        clock: Clock,
        tools: ToolRegistry | None = None,
    ) -> None:
        self._estate = estate
        self._audit_log = audit_log
        self._orchestrator = Orchestrator(
            Collaborators(
                llm=llm,
                estate=estate,
                policy=policy,
                audit_log=audit_log,
                clock=clock,
                tools=tools or default_registry(),
            )
        )
        self._outcomes: dict[str, TicketOutcome] = {}

    def process(self, ticket: Ticket) -> TicketOutcome:
        """Take one ticket through the workflow to a hand-back or an escalation."""
        outcome = self._orchestrator.run(ticket)
        self._outcomes[ticket.id] = outcome
        return outcome

    def outcome(self, ticket_id: str) -> TicketOutcome | None:
        return self._outcomes.get(ticket_id)

    def comments(self, ticket_id: str) -> tuple[Comment, ...]:
        return self._estate.comments(ticket_id)

    def audit_trail(self, ticket_id: str) -> list[AuditEvent]:
        return self._audit_log.trail(ticket_id)
