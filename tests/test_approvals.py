"""Issue 06: approval requests are answered by approvers, and paused tickets resume."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from scenario import Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant.assistant import ApprovalRefusedError
from opsassistant.models import ApprovalRequest, ApprovalStatus, AuditStep, TicketOutcomeKind
from opsassistant.state.store import JsonFileStateStore


def pause_on(h: Harness, tool: str, args: dict[str, object]) -> ApprovalRequest:
    """Process T-2001 (requester u-1003) until it pauses on an approval request."""
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", action_output(tool, args))
    outcome = h.assistant.process(make_ticket(id="T-2001", requester="u-1003"))
    assert outcome.outcome is TicketOutcomeKind.awaiting_approval
    [request] = h.assistant.pending_approvals()
    return request


def resolve_inputs(h: Harness) -> list[str]:
    return [
        "\n".join(m.content for m in r.messages)
        for r in h.llm.requests
        if r.prompt.name == "resolve"
    ]


def test_pending_approval_request_shows_what_the_approver_needs() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})

    assert request.ticket_id == "T-2001"
    assert request.status is ApprovalStatus.pending
    assert request.action.tool == "reset_mfa"
    assert request.dry_run
    assert request.rule_id == "high_risk"


def test_approve_executes_the_action_and_the_ticket_continues_to_a_hand_back() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})
    h.llm.script("resolve", hand_back_output(note="MFA reset; user can re-register."))

    outcome = h.assistant.approve(request.id, approver="a-101")

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert h.estate.state.users["u-1004"].mfa_registered is False
    assert "mfa_registered" in resolve_inputs(h)[1]
    assert h.assistant.pending_approvals() == []
    assert h.assistant.comments("T-2001")[0].text == outcome.internal_note
    answers = [
        e
        for e in h.assistant.audit_trail("T-2001")
        if e.step is AuditStep.approval and e.actor != "system"
    ]
    assert [(e.actor, e.payload["status"]) for e in answers] == [("human:a-101", "approved")]
    assert len({e.trace_id for e in h.assistant.audit_trail("T-2001")}) == 1


def test_rejection_needs_a_reason() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})

    with pytest.raises(ApprovalRefusedError):
        h.assistant.reject(request.id, approver="a-101", reason="  ")

    assert [r.id for r in h.assistant.pending_approvals()] == [request.id]


def test_rejection_reason_reaches_the_model_on_its_next_turn() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})
    h.llm.script("resolve", hand_back_output())

    outcome = h.assistant.reject(request.id, approver="a-101", reason="Identity not confirmed.")

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert "Identity not confirmed." in resolve_inputs(h)[1]
    assert h.estate.state.users["u-1004"].mfa_registered is True


def test_editing_a_group_into_admins_ends_in_a_denial() -> None:
    h = Harness()
    request = pause_on(h, "add_user_to_group", {"user_id": "u-1006", "group": "vpn-users"})
    h.llm.script("resolve", hand_back_output())

    h.assistant.edit(request.id, approver="a-101", args={"user_id": "u-1006", "group": "admins"})

    assert "u-1006" not in h.estate.state.groups["admins"]
    assert "u-1006" not in h.estate.state.groups["vpn-users"]
    assert "forbidden_target" in resolve_inputs(h)[1]


def test_an_edit_the_gate_accepts_counts_as_the_approval() -> None:
    h = Harness()
    request = pause_on(h, "add_user_to_group", {"user_id": "u-1006", "group": "vpn-users"})
    h.llm.script("resolve", hand_back_output())

    outcome = h.assistant.edit(
        request.id, approver="a-101", args={"user_id": "u-1006", "group": "finance-share"}
    )

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert "u-1006" in h.estate.state.groups["finance-share"]
    assert "u-1006" not in h.estate.state.groups["vpn-users"]


@pytest.mark.parametrize(
    "approver",
    [
        pytest.param("u-1003", id="requester_cannot_approve_own_ticket"),
        pytest.param("a-999", id="approver_role_required"),
    ],
)
def test_refused_approver_leaves_the_request_pending(approver: str) -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})

    with pytest.raises(ApprovalRefusedError):
        h.assistant.approve(request.id, approver=approver)

    assert [r.id for r in h.assistant.pending_approvals()] == [request.id]
    assert h.estate.state.users["u-1004"].mfa_registered is True


def test_a_request_can_only_be_answered_once() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})
    h.llm.script("resolve", hand_back_output())
    h.assistant.approve(request.id, approver="a-101")

    with pytest.raises(ApprovalRefusedError):
        h.assistant.approve(request.id, approver="a-101")


def test_unanswered_request_escalates_the_ticket_after_the_timeout() -> None:
    h = Harness()
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})

    h.clock.advance(timedelta(minutes=59))
    assert h.assistant.expire_approvals() == []

    h.clock.advance(timedelta(minutes=2))
    [outcome] = h.assistant.expire_approvals()

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == "service-desk"
    assert h.assistant.pending_approvals() == []
    assert h.assistant.approval(request.id).status is ApprovalStatus.timed_out
    assert "timed out" in h.assistant.comments("T-2001")[0].text
    assert h.estate.state.users["u-1004"].mfa_registered is True


@pytest.mark.parametrize("store_kind", ["memory", "file"])
def test_paused_ticket_survives_a_fresh_assistant_on_the_same_store(
    store_kind: str, tmp_path: Path
) -> None:
    store = JsonFileStateStore(tmp_path / "state.json") if store_kind == "file" else None
    h = Harness(store=store)
    request = pause_on(h, "reset_mfa", {"user_id": "u-1004"})
    h.llm.script("resolve", hand_back_output())

    fresh = h.fresh_assistant()
    [pending] = fresh.pending_approvals()
    outcome = fresh.approve(pending.id, approver="a-101")

    assert pending.id == request.id
    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert h.estate.state.users["u-1004"].mfa_registered is False
    assert fresh.outcome("T-2001") == outcome
