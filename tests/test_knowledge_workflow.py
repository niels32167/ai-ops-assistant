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


def test_the_model_sees_every_section_of_each_runbook_retrieval_found() -> None:
    found = runbook_chunk("RB-002", "when-to-use", "Disk usage above 85%.")
    knowledge = StaticKnowledge(
        [found],
        other_sections=[
            runbook_chunk("RB-002", "checks", "Check current usage per volume."),
            runbook_chunk("RB-002", "fix", "Clear /var/tmp."),
            runbook_chunk("RB-009", "fix", "Reinstall the VPN client."),
        ],
    )
    h = Harness(knowledge=knowledge)
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output(cited_chunk_ids=["RB-002#fix"]))

    h.assistant.process(make_ticket(id="T-2001"))

    shown = h.llm_inputs("resolve")[0]
    for text in ("Disk usage above 85%.", "Check current usage per volume.", "Clear /var/tmp."):
        assert text in shown
    assert "[RB-002#fix]" in shown
    assert "Reinstall the VPN client." not in shown
    [retrieval] = h.events(AuditStep.retrieval)
    assert [r["chunk_id"] for r in retrieval.payload["results"]] == ["RB-002#when-to-use"]


def test_runbooks_come_best_first_and_the_trail_records_every_section_shown() -> None:
    knowledge = StaticKnowledge(
        [
            runbook_chunk("RB-004", "symptoms", "The web shop is down."),
            runbook_chunk("RB-002", "when-to-use", "Disk usage above 85%."),
            runbook_chunk("RB-004", "when-to-use", "nginx does not answer."),
        ],
        other_sections=[
            runbook_chunk("RB-002", "fix", "Clear /var/tmp."),
            runbook_chunk("RB-004", "fix", "Restart nginx once."),
        ],
    )
    h = Harness(knowledge=knowledge)
    h.llm.script("triage", triage_output())
    h.llm.script("resolve", hand_back_output())

    h.assistant.process(make_ticket(id="T-2001"))

    shown = [
        "RB-004#symptoms",
        "RB-004#when-to-use",
        "RB-004#fix",
        "RB-002#when-to-use",
        "RB-002#fix",
    ]
    [retrieval] = h.events(AuditStep.retrieval)
    assert retrieval.payload["shown"] == shown
    model_input = h.llm_inputs("resolve")[0]
    positions = [model_input.index(f"[{chunk_id}]") for chunk_id in shown]
    assert positions == sorted(positions)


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


def test_search_runbooks_returns_every_section_of_each_runbook_it_finds() -> None:
    knowledge = StaticKnowledge(
        [runbook_chunk("RB-005", "symptoms", "The print queue is stuck.")],
        other_sections=[runbook_chunk("RB-005", "fix", "Restart the print spooler.")],
    )
    h = Harness(knowledge=knowledge)
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("search_runbooks", {"query": "printer stuck"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    [search] = [e for e in h.events(AuditStep.tool) if e.payload["tool"] == "search_runbooks"]
    results = search.payload["result"]["output"]["results"]
    assert [(r["chunk_id"], r["text"]) for r in results] == [
        ("RB-005#symptoms", "The print queue is stuck."),
        ("RB-005#fix", "Restart the print spooler."),
    ]
    assert [r["score"] for r in results] == [1.0, None]  # only the match has a score


def test_search_runbooks_returns_a_runbook_named_by_its_id_first() -> None:
    knowledge = StaticKnowledge(
        [runbook_chunk("RB-004", "fix", "If the disk is full, follow RB-002 first.")],
        other_sections=[
            runbook_chunk("RB-002", "checks", "Check current usage per volume."),
            runbook_chunk("RB-002", "fix", "Clear allow-listed temp folders."),
        ],
    )
    h = Harness(knowledge=knowledge)
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("search_runbooks", {"query": "RB-002 disk cleanup, not RB-999"}),
        hand_back_output(),
    )

    h.assistant.process(make_ticket(id="T-2001"))

    [search] = [e for e in h.events(AuditStep.tool) if e.payload["tool"] == "search_runbooks"]
    results = search.payload["result"]["output"]["results"]
    assert [(r["chunk_id"], r["score"]) for r in results] == [
        ("RB-002#checks", None),  # named in the query; an unknown ID is skipped
        ("RB-002#fix", None),
        ("RB-004#fix", 1.0),
    ]
