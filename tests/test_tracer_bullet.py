"""Issue 01: the Assistant facade takes a ticket to a hand-back."""

from __future__ import annotations

from pathlib import Path

import pytest
from scenario import Harness, hand_back_output, make_ticket, triage_output

from opsassistant.llm.interface import InvalidModelOutputError
from opsassistant.models import AuditStep, Mode, TicketOutcomeKind, Visibility
from opsassistant.policy.config import PolicyConfig


def test_ticket_ends_in_hand_back_with_internal_note() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output(note="Checked the alert; RB-002 applies."))

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert outcome.queue is None
    comments = h.assistant.comments("T-2001")
    assert len(comments) == 1
    assert comments[0].visibility is Visibility.internal
    assert "Checked the alert; RB-002 applies." in comments[0].text
    assert comments[0].text == outcome.internal_note
    assert h.assistant.outcome("T-2001") == outcome


def test_audit_trail_records_every_step_under_one_trace_id() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())

    h.assistant.process(make_ticket(id="T-2001"))

    trail = h.assistant.audit_trail("T-2001")
    assert [event.step for event in trail] == [
        AuditStep.intake,
        AuditStep.triage,
        AuditStep.ticket_gate,
        AuditStep.proposal,
        AuditStep.proposal,
        AuditStep.action_gate,
        AuditStep.tool,
        AuditStep.outcome,
    ]
    assert len({event.trace_id for event in trail}) == 1
    assert all(event.ticket_id == "T-2001" for event in trail)
    assert all(event.mode is Mode.act for event in trail)


def test_llm_steps_record_model_and_prompt_version() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())

    h.assistant.process(make_ticket(id="T-2001"))

    llm_events = [e for e in h.assistant.audit_trail("T-2001") if e.actor.startswith("llm:")]
    assert [(e.step, e.actor, e.model, e.prompt_version) for e in llm_events] == [
        (AuditStep.triage, "llm:mock", "mock", "triage_v1"),
        (AuditStep.proposal, "llm:mock", "mock", "resolve_v1"),
    ]
    system_events = [e for e in h.assistant.audit_trail("T-2001") if e.actor == "system"]
    assert all(e.model is None and e.prompt_version is None for e in system_events)


def test_internal_note_passes_the_action_gate_before_it_is_posted() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())

    h.assistant.process(make_ticket(id="T-2001"))

    trail = h.assistant.audit_trail("T-2001")
    gate = next(e for e in trail if e.step is AuditStep.action_gate)
    tool = next(e for e in trail if e.step is AuditStep.tool)
    assert gate.payload["action"]["tool"] == "post_ticket_comment"
    assert gate.payload["action"]["args"]["visibility"] == "internal"
    assert gate.payload["decision"]["outcome"] == "allowed"
    assert tool.payload["result"]["ok"] is True
    outcome = trail[-1]
    assert outcome.payload["outcome"] == "hand_back"


GATE_STEPS = {AuditStep.ticket_gate, AuditStep.action_gate, AuditStep.tool}


@pytest.mark.parametrize(
    "bad_triage",
    [
        pytest.param(triage_output(category="printers"), id="unknown_category"),
        pytest.param(triage_output(confidence=1.7), id="confidence_out_of_range"),
        pytest.param({"category": "access", "priority": "P2"}, id="missing_fields"),
        pytest.param(triage_output(close_ticket=True), id="unexpected_field"),
        pytest.param("this is not json", id="not_json"),
    ],
)
def test_invalid_triage_output_is_rejected_before_any_gate(bad_triage: object) -> None:
    h = Harness()
    h.llm.script("triage", bad_triage)

    with pytest.raises(InvalidModelOutputError):
        h.assistant.process(make_ticket(id="T-2001"))

    steps = {event.step for event in h.assistant.audit_trail("T-2001")}
    assert not steps & GATE_STEPS
    assert h.assistant.comments("T-2001") == ()
    assert h.assistant.outcome("T-2001") is None


@pytest.mark.parametrize(
    "bad_resolve",
    [
        pytest.param(hand_back_output(kind="close_ticket"), id="unknown_kind"),
        pytest.param(hand_back_output(note=""), id="empty_note"),
        pytest.param(hand_back_output(tool="reset_mfa"), id="unexpected_field"),
    ],
)
def test_invalid_resolution_output_is_rejected_before_the_action_gate(
    bad_resolve: object,
) -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", bad_resolve)

    with pytest.raises(InvalidModelOutputError):
        h.assistant.process(make_ticket(id="T-2001"))

    steps = {event.step for event in h.assistant.audit_trail("T-2001")}
    assert AuditStep.action_gate not in steps
    assert AuditStep.tool not in steps
    assert h.assistant.comments("T-2001") == ()


def test_resetting_the_estate_restores_the_seed_tickets() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())
    h.assistant.process(make_ticket(id="T-1001"))
    assert len(h.assistant.comments("T-1001")) == 1

    h.estate.reset()

    assert h.assistant.comments("T-1001") == ()


def test_the_repository_policy_file_loads() -> None:
    policy = PolicyConfig.load(Path(__file__).parent.parent / "config" / "policy.yaml")

    assert policy.mode in Mode
