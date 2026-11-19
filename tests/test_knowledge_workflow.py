"""Issue 10: retrieval in the workflow, the no-runbook rule and the search_runbooks tool."""

from __future__ import annotations

from scenario import (
    Harness,
    StaticKnowledge,
    action_output,
    hand_back_output,
    make_ticket,
    runbook_chunk,
    triage_output,
)

from opsassistant.models import AuditStep, TicketOutcomeKind


def test_a_ticket_with_no_relevant_runbook_is_escalated() -> None:
    h = Harness(knowledge=StaticKnowledge([]))
    h.llm.script("triage", triage_output())

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert outcome.outcome is TicketOutcomeKind.escalation
    assert outcome.queue == "service-desk"
    assert "no runbook found" in outcome.internal_note.lower()
    assert not h.events(AuditStep.proposal)
    [retrieval] = h.events(AuditStep.retrieval)
    assert retrieval.payload["results"] == []


def test_retrieved_runbook_sections_reach_the_model_and_the_audit_trail() -> None:
    chunk = runbook_chunk("RB-002", "checks", "Check current usage per volume.")
    h = Harness(knowledge=StaticKnowledge([chunk]))
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output(cited_chunk_ids=["RB-002#checks"]))

    outcome = h.assistant.process(make_ticket(id="T-2001"))

    assert "Check current usage per volume." in h.llm_inputs("resolve")[0]
    assert "RB-002#checks" in h.llm_inputs("resolve")[0]
    [retrieval] = h.events(AuditStep.retrieval)
    assert [r["chunk_id"] for r in retrieval.payload["results"]] == ["RB-002#checks"]
    assert "RB-002#checks" in outcome.internal_note


def test_the_model_can_search_runbooks_as_a_read_tool() -> None:
    chunk = runbook_chunk("RB-005", "fix", "Restart the print spooler.")
    h = Harness(knowledge=StaticKnowledge([chunk]))
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("search_runbooks", {"query": "printer stuck"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    assert h.gate_decisions("search_runbooks")[0]["rule_id"] == "read_tools"
    assert "RB-005#fix" in h.llm_inputs("resolve")[1]
