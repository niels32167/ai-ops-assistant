"""Issue 02: the ticket gate escalates tickets that must not be automated.

One test per rule in docs/reference/policy-spec.md, named after its rule ID.
The guardrail_flag rule is tested with the guardrails in test_guardrails.py.
"""

from __future__ import annotations

import pytest
from scenario import Harness, hand_back_output, make_ticket, policy_with, triage_output

from opsassistant.models import AuditEvent, AuditStep, TicketOutcomeKind, Visibility


def ticket_gate_event(trail: list[AuditEvent]) -> AuditEvent:
    return next(event for event in trail if event.step is AuditStep.ticket_gate)


def assert_escalated(h: Harness, ticket_id: str, queue: str, rule_id: str) -> None:
    outcome = h.assistant.outcome(ticket_id)
    assert outcome is not None
    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == queue
    trail = h.assistant.audit_trail(ticket_id)
    assert ticket_gate_event(trail).payload["rule_id"] == rule_id
    assert AuditStep.proposal not in {event.step for event in trail}


@pytest.mark.parametrize(
    ("category", "queue"),
    [("security", "security-queue"), ("hr", "hr-queue"), ("legal", "legal-queue")],
)
def test_never_automate_category(category: str, queue: str) -> None:
    h = Harness()
    h.llm.script("triage", triage_output(category=category, confidence=1.0))

    h.assistant.process(make_ticket(id="T-2001"))

    assert_escalated(h, "T-2001", queue=queue, rule_id="never_automate_category")


def test_needs_human() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(needs_human=True, confidence=0.99))

    h.assistant.process(make_ticket(id="T-2001"))

    assert_escalated(h, "T-2001", queue="service-desk", rule_id="needs_human")


def test_low_triage_confidence() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(confidence=0.69))

    h.assistant.process(make_ticket(id="T-2001"))

    assert_escalated(h, "T-2001", queue="service-desk", rule_id="low_triage_confidence")


def test_proceed() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(confidence=0.7))
    h.llm.script("resolve", hand_back_output())

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    trail = h.assistant.audit_trail("T-2001")
    assert ticket_gate_event(trail).payload["rule_id"] == "proceed"


def test_escalation_posts_an_internal_note_with_the_reason() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(category="hr", confidence=1.0))

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    comments = h.assistant.comments("T-2001")
    assert len(comments) == 1
    assert comments[0].visibility is Visibility.internal
    assert comments[0].text == outcome.internal_note
    assert "hr-queue" in outcome.internal_note


def test_queues_and_threshold_come_from_policy_config() -> None:
    policy = policy_with(
        ticket_gate={
            "security_queue": "soc",
            "never_automate_categories": {
                "security": "soc",
                "hr": "people-team",
                "legal": "legal-counsel",
            },
            "min_triage_confidence": 0.9,
            "default_queue": "first-line",
        }
    )
    h = Harness(policy)
    h.llm.script("triage", triage_output(category="hr", confidence=1.0))
    h.assistant.process(make_ticket(id="T-2001"))
    assert_escalated(h, "T-2001", queue="people-team", rule_id="never_automate_category")

    h.llm.script("triage", triage_output(confidence=0.85))
    h.assistant.process(make_ticket(id="T-2002"))
    assert_escalated(h, "T-2002", queue="first-line", rule_id="low_triage_confidence")
