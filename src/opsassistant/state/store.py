"""The state store: mutable state that must outlive one CLI invocation.

It holds ticket outcomes, approval requests and paused tickets. The audit log is kept
separately and is never written through here.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from opsassistant.models import ApprovalRequest, TicketOutcome
from opsassistant.workflow.paused import PausedTicket


class StoreData(BaseModel):
    outcomes: dict[str, TicketOutcome] = Field(default_factory=dict)
    approvals: dict[str, ApprovalRequest] = Field(default_factory=dict)
    paused: dict[str, PausedTicket] = Field(default_factory=dict)
    """Keyed by the approval request the ticket waits on."""


class Storage(Protocol):
    def load(self) -> StoreData: ...
    def save(self, data: StoreData) -> None: ...


class MemoryStorage:
    def __init__(self) -> None:
        self._data = StoreData()

    def load(self) -> StoreData:
        return self._data

    def save(self, data: StoreData) -> None:
        self._data = data


class JsonFileStorage:
    """One JSON file, so separate CLI invocations share the state."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> StoreData:
        if not self._path.exists():
            return StoreData()
        return StoreData.model_validate_json(self._path.read_text(encoding="utf-8"))

    def save(self, data: StoreData) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file and rename, so a crash never leaves half a file.
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data.model_dump_json(indent=2))
        os.replace(tmp, self._path)


class StateStore:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    @classmethod
    def in_memory(cls) -> StateStore:
        return cls(MemoryStorage())

    @classmethod
    def json_file(cls, path: Path) -> StateStore:
        return cls(JsonFileStorage(path))

    def save_outcome(self, outcome: TicketOutcome) -> None:
        data = self._storage.load()
        data.outcomes[outcome.ticket_id] = outcome
        self._storage.save(data)

    def outcome(self, ticket_id: str) -> TicketOutcome | None:
        return self._storage.load().outcomes.get(ticket_id)

    def save_approval(self, request: ApprovalRequest) -> None:
        data = self._storage.load()
        data.approvals[request.id] = request
        self._storage.save(data)

    def approval(self, request_id: str) -> ApprovalRequest | None:
        return self._storage.load().approvals.get(request_id)

    def approvals(self) -> list[ApprovalRequest]:
        return list(self._storage.load().approvals.values())

    def save_paused(self, paused: PausedTicket) -> None:
        data = self._storage.load()
        data.paused[paused.request_id] = paused
        self._storage.save(data)

    def paused(self, request_id: str) -> PausedTicket | None:
        return self._storage.load().paused.get(request_id)

    def drop_paused(self, request_id: str) -> None:
        data = self._storage.load()
        data.paused.pop(request_id, None)
        self._storage.save(data)
