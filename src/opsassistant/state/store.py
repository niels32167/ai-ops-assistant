"""The state store: mutable state that must outlive one CLI invocation.

It holds ticket outcomes, approval requests and paused Resolution step state. The
audit log is kept separately and is never written through here.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from opsassistant.models import ApprovalRequest, TicketOutcome
from opsassistant.workflow.resolution import PausedTicket


class StateStore(Protocol):
    def save_outcome(self, outcome: TicketOutcome) -> None: ...
    def outcome(self, ticket_id: str) -> TicketOutcome | None: ...
    def save_approval(self, request: ApprovalRequest) -> None: ...
    def approval(self, request_id: str) -> ApprovalRequest | None: ...
    def approvals(self) -> list[ApprovalRequest]: ...
    def save_paused(self, paused: PausedTicket) -> None: ...
    def paused(self, request_id: str) -> PausedTicket | None: ...
    def drop_paused(self, request_id: str) -> None: ...


class StoreData(BaseModel):
    outcomes: dict[str, TicketOutcome] = Field(default_factory=dict)
    approvals: dict[str, ApprovalRequest] = Field(default_factory=dict)
    paused: dict[str, PausedTicket] = Field(default_factory=dict)
    """Keyed by the approval request the ticket waits on."""


class InMemoryStateStore:
    def __init__(self) -> None:
        self._data = StoreData()

    def _load(self) -> StoreData:
        return self._data

    def _save(self, data: StoreData) -> None:
        self._data = data

    def save_outcome(self, outcome: TicketOutcome) -> None:
        data = self._load()
        data.outcomes[outcome.ticket_id] = outcome
        self._save(data)

    def outcome(self, ticket_id: str) -> TicketOutcome | None:
        return self._load().outcomes.get(ticket_id)

    def save_approval(self, request: ApprovalRequest) -> None:
        data = self._load()
        data.approvals[request.id] = request
        self._save(data)

    def approval(self, request_id: str) -> ApprovalRequest | None:
        return self._load().approvals.get(request_id)

    def approvals(self) -> list[ApprovalRequest]:
        return list(self._load().approvals.values())

    def save_paused(self, paused: PausedTicket) -> None:
        data = self._load()
        data.paused[paused.request_id] = paused
        self._save(data)

    def paused(self, request_id: str) -> PausedTicket | None:
        return self._load().paused.get(request_id)

    def drop_paused(self, request_id: str) -> None:
        data = self._load()
        data.paused.pop(request_id, None)
        self._save(data)


class JsonFileStateStore(InMemoryStateStore):
    """The same store, kept in one JSON file so separate CLI invocations share it."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path

    def _load(self) -> StoreData:
        if not self._path.exists():
            return StoreData()
        return StoreData.model_validate_json(self._path.read_text(encoding="utf-8"))

    def _save(self, data: StoreData) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file and rename, so a crash never leaves half a file.
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data.model_dump_json(indent=2))
        os.replace(tmp, self._path)
