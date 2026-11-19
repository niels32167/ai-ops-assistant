"""Issue 04: the Resolution step loop, read tools and the first action-gate rules."""

from __future__ import annotations

from typing import Any

import pytest
from scenario import Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant.models import AuditEvent, AuditStep, TicketOutcomeKind


def gate_events(h: Harness, ticket_id: str) -> list[AuditEvent]:
    return [e for e in h.assistant.audit_trail(ticket_id) if e.step is AuditStep.action_gate]


def resolve_inputs(h: Harness) -> list[str]:
    """What the model saw on each Resolution step turn."""
    return [
        "\n".join(m.content for m in request.messages)
        for request in h.llm.requests
        if request.prompt.name == "resolve"
    ]


def test_read_result_is_fed_back_and_reported_in_the_internal_note() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("check_disk_usage", {"host": "app-test-01"}),
        hand_back_output(note="Disk is nearly full; RB-002 fix applies."),
    )

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert "93" in resolve_inputs(h)[1]
    assert "check_disk_usage" in outcome.internal_note
    assert "93" in outcome.internal_note
    decisions = [
        (e.payload["action"]["tool"], e.payload["decision"]) for e in gate_events(h, "T-2001")
    ]
    assert [(tool, d["outcome"], d["rule_id"]) for tool, d in decisions] == [
        ("check_disk_usage", "allowed", "read_tools"),
        ("post_ticket_comment", "allowed", "low_risk"),
    ]


def test_actions_run_one_at_a_time_with_each_result_fed_back() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("get_service_status", {"host": "fs-01", "service": "print-spooler"}),
        action_output("check_disk_usage", {"host": "fs-01"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    seen = resolve_inputs(h)
    assert len(seen) == 3
    assert "failed" in seen[1]
    assert "48" not in seen[1]
    assert "48" in seen[2]


def test_get_ticket_for_another_ticket_fails_validation_before_the_gate() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("get_ticket", {"ticket_id": "T-1001"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    assert "T-1001" in resolve_inputs(h)[1]
    assert "error" in resolve_inputs(h)[1].lower()
    assert [e.payload["action"]["tool"] for e in gate_events(h, "T-2001")] == [
        "post_ticket_comment"
    ]


def test_get_ticket_for_the_current_ticket_returns_redacted_content() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("get_ticket", {"ticket_id": "T-2001"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001", body="Mail me at jane.doe@example.com"))

    assert "[EMAIL]" in resolve_inputs(h)[1]
    assert "jane.doe@example.com" not in resolve_inputs(h)[1]
    assert gate_events(h, "T-2001")[0].payload["decision"]["rule_id"] == "read_tools"


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        pytest.param("run_shell", {"command": "rm -rf /"}, id="unknown_tool"),
        pytest.param("check_disk_usage", {}, id="missing_argument"),
        pytest.param("check_disk_usage", {"host": "mail-01"}, id="unknown_host"),
        pytest.param("check_disk_usage", {"host": "fs-01", "sudo": True}, id="extra_argument"),
        pytest.param(
            "get_service_status", {"host": "fs-01", "service": "nginx"}, id="service_not_on_host"
        ),
    ],
)
def test_invalid_proposal_goes_back_to_the_model_as_a_tool_error(
    tool: str, args: dict[str, Any]
) -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", action_output(tool, args), hand_back_output())

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert "error" in resolve_inputs(h)[1].lower()
    assert [e.payload["action"]["tool"] for e in gate_events(h, "T-2001")] == [
        "post_ticket_comment"
    ]


def test_escalation_request_ends_the_ticket_in_an_escalation() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        {"kind": "escalation", "reason": "No runbook covers a failed RAID controller."},
    )

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == "service-desk"
    assert "No runbook covers a failed RAID controller." in outcome.internal_note
    assert h.assistant.comments("T-2001")[0].text == outcome.internal_note


def test_every_tool_call_is_gated_before_it_runs() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("check_disk_usage", {"host": "app-test-01"}),
        action_output("get_ticket", {"ticket_id": "T-2001"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    trail = h.assistant.audit_trail("T-2001")
    executed = [i for i, e in enumerate(trail) if e.step is AuditStep.tool]
    assert len(executed) == 3
    for index in executed:
        before = trail[index - 1]
        assert before.step is AuditStep.action_gate
        assert before.payload["action"]["tool"] == trail[index].payload["tool"]


def test_public_reply_needs_an_approval_request_and_pauses_the_ticket() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output(
            "post_ticket_comment",
            {"ticket_id": "T-2001", "text": "We are on it.", "visibility": "public"},
        ),
    )

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.awaiting_approval
    assert h.assistant.comments("T-2001") == ()
    gate = gate_events(h, "T-2001")[0]
    assert gate.payload["decision"]["outcome"] == "approval_request"
    assert gate.payload["decision"]["rule_id"] == "public_reply"
