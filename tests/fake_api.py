"""A fake provider API behind a mock HTTP transport, for the adapter contract tests.

The real provider SDK sends real HTTP requests to it; it answers with recorded
responses from a fixtures folder and keeps every request it received.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2


class FakeApi:
    def __init__(self, fixtures: Path, *responses: tuple[int, str] | Exception) -> None:
        self._fixtures = fixtures
        self._responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        status, fixture = response
        body = json.loads((self._fixtures / fixture).read_text(encoding="utf-8"))
        return httpx2.Response(status, json=body)

    def http_client(self) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(self.handle))

    def body(self, index: int = -1) -> Any:
        return json.loads(self.requests[index].content)


def no_sleep() -> tuple[list[float], Callable[[float], None]]:
    """A sleep that only records how long it was asked to wait."""
    slept: list[float] = []
    return slept, slept.append
