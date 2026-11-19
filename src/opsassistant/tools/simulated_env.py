"""A small, fake estate and ticket system. Every tool acts on this, never on real systems.

``reset()`` puts everything back to the seed state, so demo and evaluation runs are
reproducible.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from opsassistant.models import Channel, Ticket, Visibility

Env = Literal["prod", "test"]
ServiceState = Literal["running", "stopped", "failed"]


@dataclass
class Host:
    name: str
    env: Env
    services: dict[str, ServiceState]
    disk_used_percent: int


@dataclass
class User:
    id: str
    display_name: str


@dataclass(frozen=True)
class Comment:
    author: str
    text: str
    visibility: Visibility
    created_at: datetime


@dataclass
class TicketRecord:
    ticket: Ticket
    comments: list[Comment] = field(default_factory=list)


@dataclass
class EstateState:
    hosts: dict[str, Host]
    users: dict[str, User]
    groups: dict[str, set[str]]
    tickets: dict[str, TicketRecord]


class UnknownTicketError(KeyError):
    pass


def _seed_state() -> EstateState:
    hosts = [
        Host("app-test-01", "test", {"nginx": "running"}, disk_used_percent=93),
        Host("app-prod-01", "prod", {"nginx": "running"}, disk_used_percent=61),
        Host("db-prod-01", "prod", {"backup-agent": "running"}, disk_used_percent=72),
        Host("fs-01", "prod", {"print-spooler": "failed"}, disk_used_percent=48),
    ]
    users = [User(f"u-{1001 + i}", f"User {1001 + i}") for i in range(10)]
    groups = {
        "vpn-users": {"u-1001", "u-1002", "u-1004"},
        "finance-share": {"u-1005"},
        "admins": {"u-1010"},
    }
    seeded_at = datetime(2026, 11, 18, 8, 0, tzinfo=UTC)
    tickets = [
        Ticket(
            id="T-1001",
            created_at=seeded_at,
            requester="u-1002",
            subject="Printer queue stuck",
            body="Nothing prints on the second floor.",
            channel=Channel.portal,
            language="en",
        ),
        Ticket(
            id="T-1002",
            created_at=seeded_at,
            requester="u-1007",
            subject="Need access to finance share",
            body="I started in finance this week and need the shared folder.",
            channel=Channel.email,
            language="en",
        ),
    ]
    return EstateState(
        hosts={host.name: host for host in hosts},
        users={user.id: user for user in users},
        groups=groups,
        tickets={ticket.id: TicketRecord(ticket) for ticket in tickets},
    )


class SimulatedEstate:
    def __init__(self, seed: EstateState) -> None:
        self._seed = seed
        self.state = copy.deepcopy(seed)

    @classmethod
    def seeded(cls) -> SimulatedEstate:
        return cls(_seed_state())

    def reset(self) -> None:
        self.state = copy.deepcopy(self._seed)

    # Ticket system

    def add_ticket(self, ticket: Ticket) -> None:
        if ticket.id not in self.state.tickets:
            self.state.tickets[ticket.id] = TicketRecord(ticket)

    def ticket(self, ticket_id: str) -> Ticket:
        return self._record(ticket_id).ticket

    def comments(self, ticket_id: str) -> tuple[Comment, ...]:
        return tuple(self._record(ticket_id).comments)

    def add_comment(
        self, ticket_id: str, author: str, text: str, visibility: Visibility, at: datetime
    ) -> Comment:
        comment = Comment(author=author, text=text, visibility=visibility, created_at=at)
        self._record(ticket_id).comments.append(comment)
        return comment

    def _record(self, ticket_id: str) -> TicketRecord:
        try:
            return self.state.tickets[ticket_id]
        except KeyError:
            raise UnknownTicketError(ticket_id) from None
