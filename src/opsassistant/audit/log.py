"""The audit log: append and read, nothing else.

There is deliberately no operation to update or delete an event. The log only ever
receives redacted content, and it is kept apart from the mutable state store.
"""

from __future__ import annotations

import os
from pathlib import Path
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


class JsonlAuditLog:
    """One JSON event per line in a file that is only ever opened for appending.

    Each append is flushed and synced to disk before it returns, so an event that was
    recorded survives a crash.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def append(self, event: AuditEvent) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(event.model_dump_json() + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def trail(self, ticket_id: str) -> list[AuditEvent]:
        if not self._path.exists():
            return []
        with self._path.open(encoding="utf-8") as handle:
            events = (AuditEvent.model_validate_json(line) for line in handle if line.strip())
            return [event for event in events if event.ticket_id == ticket_id]
