"""The audit log: append and read, nothing else.

There is deliberately no operation to update or delete an event.
"""

from __future__ import annotations

from typing import Protocol

from opsassistant.models import AuditEvent


class AuditLog(Protocol):
    def append(self, event: AuditEvent) -> None: ...

    def trail(self, ticket_id: str) -> list[AuditEvent]:
        """All events for one ticket, in the order they were appended."""
        ...


class InMemoryAuditLog:
    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self._events.append(event)

    def trail(self, ticket_id: str) -> list[AuditEvent]:
        return [event for event in self._events if event.ticket_id == ticket_id]
