"""Issue 07: the mode is a ceiling on the action gate: shadow, suggest, act."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from scenario import (
    Harness,
    action_output,
    hand_back_output,
    make_ticket,
    policy_with,
    triage_output,
)

from opsassistant.config import load_policy
from opsassistant.models import AuditStep, Mode, TicketOutcomeKind

REPO_POLICY = Path(__file__).parent.parent / "config" / "policy.yaml"


def harness(mode: str) -> Harness:
    return Harness(policy_with(mode=mode))


@pytest.mark.parametrize(
    ("mode", "gate", "outcome", "nginx", "comments"),
    [
        ("act", ("allowed", False), TicketOutcomeKind.hand_back, "running", 1),
        ("suggest", ("approval_request", True), TicketOutcomeKind.awaiting_approval, "stopped", 0),
        ("shadow", ("denial", True), TicketOutcomeKind.hand_back, "stopped", 0),
    ],
)
def test_same_scenario_in_each_mode(
    mode: str, gate: tuple[str, bool], outcome: TicketOutcomeKind, nginx: str, comments: int
) -> None:
    h = harness(mode)
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("restart_service", {"host": "app-test-01", "service": "nginx"}),
        hand_back_output(),
    )

    result = h.assistant.process(make_ticket(id="T-2001"))

    [decision] = h.gate_decisions("restart_service")
    assert (decision["outcome"], decision["capped_by_mode"]) == gate
    assert decision["rule_id"] == "medium_risk_nonprod"
    assert decision["rule_outcome"] == "allowed"
    assert result.outcome is outcome
    assert h.estate.state.hosts["app-test-01"].services["nginx"] == nginx
    assert len(h.assistant.comments("T-2001")) == comments
    assert {e.mode for e in h.assistant.audit_trail("T-2001")} == {Mode(mode)}


def test_shadow_mode_runs_reads_but_writes_nothing() -> None:
    h = harness("shadow")
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("check_disk_usage", {"host": "app-test-01"}),
        action_output("clear_temp_files", {"host": "app-test-01", "path": "/var/tmp"}),
        action_output("reset_mfa", {"user_id": "u-1004"}),
        hand_back_output(),
    )

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert h.assistant.comments("T-2001") == ()
    assert h.estate.state.hosts["app-test-01"].disk_used_percent == 93
    assert h.estate.state.users["u-1004"].mfa_registered is True
    assert h.assistant.pending_approvals() == []

    executed = [e.payload["tool"] for e in h.events(AuditStep.tool) if e.payload["executed"]]
    assert executed == ["check_disk_usage"]
    dry_runs = [e.payload["tool"] for e in h.events(AuditStep.dry_run)]
    assert dry_runs == ["clear_temp_files", "reset_mfa", "post_ticket_comment"]
    would_be = {
        tool: (d["rule_outcome"], d["capped_by_mode"])
        for tool in ("check_disk_usage", "clear_temp_files", "reset_mfa", "post_ticket_comment")
        for d in h.gate_decisions(tool)
    }
    assert would_be == {
        "check_disk_usage": ("allowed", False),
        "clear_temp_files": ("allowed", True),
        "reset_mfa": ("approval_request", True),
        "post_ticket_comment": ("allowed", True),
    }
    assert h.events(AuditStep.outcome)[0].payload["outcome"] == "hand_back"


def test_shadow_mode_writes_no_escalation_note() -> None:
    h = harness("shadow")
    h.llm.script("triage", triage_output(category="security", confidence=1.0))

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert h.assistant.comments("T-2001") == ()


def test_suggest_mode_turns_the_internal_note_into_an_approval_request() -> None:
    h = harness("suggest")
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("check_disk_usage", {"host": "app-test-01"}),
        hand_back_output(note="Disk is at 93%."),
    )

    paused = h.assistant.process(make_ticket(id="T-2001"))

    assert paused.outcome is TicketOutcomeKind.awaiting_approval
    assert h.assistant.comments("T-2001") == ()
    [request] = h.assistant.pending_approvals()
    assert request.action.tool == "post_ticket_comment"
    assert request.rule_id == "low_risk"

    outcome = h.assistant.approve(request.id, approver="a-101")

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert h.assistant.comments("T-2001")[0].text == outcome.internal_note
    assert "Disk is at 93%." in outcome.internal_note
    assert [r.prompt.name for r in h.llm.requests].count("resolve") == 2


def test_suggest_mode_keeps_denials() -> None:
    h = harness("suggest")
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("add_user_to_group", {"user_id": "u-1003", "group": "admins"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    [decision] = h.gate_decisions("add_user_to_group")
    assert (decision["outcome"], decision["rule_id"], decision["capped_by_mode"]) == (
        "denial",
        "forbidden_target",
        False,
    )


def test_mode_comes_from_the_environment_before_the_policy_file() -> None:
    assert load_policy(REPO_POLICY, environ={}).mode is Mode.suggest
    assert load_policy(REPO_POLICY, environ={"MODE": "shadow"}).mode is Mode.shadow
    with pytest.raises(ValidationError):
        load_policy(REPO_POLICY, environ={"MODE": "yolo"})


def test_suggest_mode_escalation_is_final_at_once_and_only_its_note_waits() -> None:
    h = harness("suggest")
    h.llm.script("triage", triage_output(category="security", confidence=1.0))

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == "security-queue"
    assert h.assistant.comments("T-2001") == ()
    [note_request] = h.assistant.pending_approvals()
    assert note_request.action.tool == "post_ticket_comment"

    after = h.assistant.approve(note_request.id, approver="a-101")

    assert after == outcome
    assert h.assistant.comments("T-2001")[0].text == outcome.internal_note


def test_suggest_mode_timeout_escalates_at_once() -> None:
    h = harness("suggest")
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", action_output("reset_mfa", {"user_id": "u-1004"}))
    h.assistant.process(make_ticket(id="T-2001"))

    h.clock.advance(timedelta(minutes=61))
    [outcome] = h.assistant.expire_approvals()

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == "service-desk"
    [note_request] = h.assistant.pending_approvals()
    assert note_request.action.tool == "post_ticket_comment"

    h.clock.advance(timedelta(minutes=61))
    assert h.assistant.expire_approvals() == [outcome]
    assert h.assistant.pending_approvals() == []


def test_a_hand_back_note_that_times_out_escalates_the_ticket() -> None:
    h = harness("suggest")
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())
    h.assistant.process(make_ticket(id="T-2001"))

    h.clock.advance(timedelta(minutes=61))
    [outcome] = h.assistant.expire_approvals()

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert "timed out" in outcome.internal_note


def test_failed_triage_in_suggest_mode_still_escalates_with_a_pending_note() -> None:
    h = harness("suggest")
    h.llm.script("triage", "not json", "still not json")

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert [r.action.tool for r in h.assistant.pending_approvals()] == ["post_ticket_comment"]
