"""Issue 08: limits and error handling, as in the architecture spec's error table."""

from __future__ import annotations

from datetime import timedelta

from scenario import START, Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant.config import Limits
from opsassistant.llm.interface import LLMUnavailableError
from opsassistant.llm.mock import MockLLM
from opsassistant.models import AuditEvent, AuditStep, TicketOutcomeKind


def trail_steps(h: Harness, step: AuditStep) -> list[AuditEvent]:
    return [e for e in h.assistant.audit_trail("T-2001") if e.step is step]


def requests_for(h: Harness, prompt: str) -> list[str]:
    return [
        "\n".join(m.content for m in r.messages) for r in h.llm.requests if r.prompt.name == prompt
    ]


def assert_escalated(h: Harness, queue: str = "service-desk") -> str:
    outcome = h.assistant.outcome("T-2001")
    assert outcome is not None
    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == queue
    assert h.assistant.comments("T-2001")[0].text == outcome.internal_note
    return outcome.internal_note


def test_invalid_output_twice_leads_to_an_escalation() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(category="printers"), triage_output(priority="P9"))

    h.assistant.process(make_ticket(id="T-2001"))

    note = assert_escalated(h)
    assert "invalid" in note.lower()
    assert len(requests_for(h, "triage")) == 2
    assert trail_steps(h, AuditStep.error)
    assert not trail_steps(h, AuditStep.ticket_gate)


def test_invalid_then_valid_output_succeeds_and_the_retry_carries_the_error() -> None:
    h = Harness()
    h.llm.script("triage", triage_output(category="printers"), triage_output())
    h.llm.script("resolve", hand_back_output())

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    first, second = requests_for(h, "triage")
    assert "printers" not in first
    assert "printers" in second
    assert "category" in second


def test_invalid_resolution_output_twice_escalates_before_any_gate() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", {"kind": "close_ticket"}, {"kind": "close_ticket"})

    h.assistant.process(make_ticket(id="T-2001"))

    assert_escalated(h)
    gated = [e.payload["action"]["tool"] for e in trail_steps(h, AuditStep.action_gate)]
    assert gated == ["post_ticket_comment"]


def test_llm_timeouts_are_retried_with_backoff_then_escalated() -> None:
    h = Harness()
    timeout = LLMUnavailableError("request timed out")
    h.llm.script("triage", timeout, timeout, timeout)

    h.assistant.process(make_ticket(id="T-2001"))

    assert_escalated(h)
    assert len(requests_for(h, "triage")) == 3
    errors = trail_steps(h, AuditStep.error)
    assert errors
    assert "timed out" in errors[0].payload["error"]
    assert h.clock.now() > START


def test_a_timeout_followed_by_success_carries_on() -> None:
    h = Harness()
    h.llm.script("triage", LLMUnavailableError("request timed out"), triage_output())
    h.llm.script("resolve", hand_back_output())

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back


def test_a_failed_write_stops_and_escalates_without_a_retry() -> None:
    h = Harness()
    h.estate.state.hosts["app-test-01"].broken_services.add("nginx")
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve", action_output("restart_service", {"host": "app-test-01", "service": "nginx"})
    )

    h.assistant.process(make_ticket(id="T-2001"))

    note = assert_escalated(h)
    assert "failed to start" in note
    executed = [
        e
        for e in trail_steps(h, AuditStep.tool)
        if e.payload["executed"] and e.payload["tool"] == "restart_service"
    ]
    assert len(executed) == 1
    assert len(requests_for(h, "resolve")) == 1


def test_a_failed_read_goes_back_to_the_model() -> None:
    h = Harness()
    h.estate.state.hosts["fs-01"].reachable = False
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve", action_output("check_disk_usage", {"host": "fs-01"}), hand_back_output()
    )

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.hand_back
    assert "unreachable" in requests_for(h, "resolve")[1]


def test_step_limit_escalates_with_what_was_done_so_far() -> None:
    h = Harness(limits=Limits(max_steps=3))
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", *[action_output("check_disk_usage", {"host": "app-test-01"})] * 10)

    h.assistant.process(make_ticket(id="T-2001"))

    note = assert_escalated(h)
    assert "step limit" in note.lower()
    assert note.count("check_disk_usage") == 3
    assert len(requests_for(h, "resolve")) == 3


def test_token_limit_escalates() -> None:
    h = Harness(limits=Limits(max_tokens_per_ticket=600))
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", *[action_output("check_disk_usage", {"host": "app-test-01"})] * 10)

    h.assistant.process(make_ticket(id="T-2001"))

    note = assert_escalated(h)
    assert "token limit" in note.lower()


def test_cost_limit_escalates() -> None:
    h = Harness(llm=MockLLM(cost_per_1k_tokens=0.01), limits=Limits(max_cost_per_ticket=0.01))
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", *[action_output("check_disk_usage", {"host": "app-test-01"})] * 10)

    h.assistant.process(make_ticket(id="T-2001"))

    note = assert_escalated(h)
    assert "cost limit" in note.lower()


def test_budget_counters_survive_a_pause() -> None:
    h = Harness(limits=Limits(max_steps=2))
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("reset_mfa", {"user_id": "u-1004"}),
        action_output("check_disk_usage", {"host": "app-test-01"}),
        hand_back_output(),
    )
    h.assistant.process(make_ticket(id="T-2001"))
    [request] = h.assistant.pending_approvals()
    h.clock.advance(timedelta(minutes=5))

    h.fresh_assistant().approve(request.id, approver="a-101")

    note = assert_escalated(h)
    assert "step limit" in note.lower()


def test_every_llm_call_records_usage_latency_and_cost() -> None:
    h = Harness(llm=MockLLM(cost_per_1k_tokens=0.002))
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())

    h.assistant.process(make_ticket(id="T-2001"))

    llm_events = [e for e in h.assistant.audit_trail("T-2001") if e.actor == "llm:mock"]
    assert len(llm_events) == 2
    for event in llm_events:
        usage = event.payload["usage"]
        assert usage["input_tokens"] > 0
        assert usage["output_tokens"] > 0
        assert usage["cost_usd"] > 0
        assert event.payload["latency_ms"] >= 0
