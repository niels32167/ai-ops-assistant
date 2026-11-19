"""Issue 09: the append-only audit log on disk."""

from __future__ import annotations

from pathlib import Path

from scenario import Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant.audit.log import InMemoryAuditLog, JsonlAuditLog
from opsassistant.models import AuditStep


def test_the_log_interface_can_only_append_and_read() -> None:
    for log_class in (InMemoryAuditLog, JsonlAuditLog):
        public = {name for name in dir(log_class) if not name.startswith("_")}
        assert public == {"append", "trail"}


def test_reopened_log_returns_earlier_events_unchanged_and_in_order(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    h = Harness()
    h.audit_log = JsonlAuditLog(path)
    assistant = h.fresh_assistant()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())
    assistant.process(make_ticket(id="T-2001"))
    written = assistant.audit_trail("T-2001")

    reopened = JsonlAuditLog(path)

    assert reopened.trail("T-2001") == written
    assert written[0].step is AuditStep.intake
    assert written[-1].step is AuditStep.outcome


def test_one_ticket_trail_reads_on_its_own_when_tickets_interleave() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(), triage_output())
    h.llm.script(
        "resolve",
        action_output("reset_mfa", {"user_id": "u-1004"}),
        hand_back_output(),
        hand_back_output(),
    )
    h.assistant.process(make_ticket(id="T-2001"))
    h.assistant.process(make_ticket(id="T-2002"))
    [request] = h.assistant.pending_approvals()
    h.assistant.approve(request.id, approver="a-101")

    first = h.assistant.audit_trail("T-2001")
    second = h.assistant.audit_trail("T-2002")

    assert {e.ticket_id for e in first} == {"T-2001"}
    assert {e.ticket_id for e in second} == {"T-2002"}
    assert len({e.trace_id for e in first}) == 1
    first_steps = [e.step for e in first]
    assert first_steps[0] is AuditStep.intake
    assert first_steps[-1] is AuditStep.outcome
    assert first_steps.index(AuditStep.approval) < first_steps.index(AuditStep.outcome)
    assert [e.ts for e in first] == sorted(e.ts for e in first)
