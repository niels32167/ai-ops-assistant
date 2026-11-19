"""Every test runs once per audit log implementation, so the facade scenarios prove that
the file-backed log behaves exactly like the in-memory one."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import scenario

from opsassistant.audit.log import AuditLog, InMemoryAuditLog, JsonlAuditLog


@pytest.fixture(autouse=True, params=["memory", "jsonl"])
def audit_log_kind(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    def make() -> AuditLog:
        if request.param == "jsonl":
            return JsonlAuditLog(tmp_path / "audit.jsonl")
        return InMemoryAuditLog()

    original = scenario.make_audit_log
    scenario.make_audit_log = make
    yield str(request.param)
    scenario.make_audit_log = original
