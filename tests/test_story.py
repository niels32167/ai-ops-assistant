"""The demo's plain-language story, where it has no ready-made wording."""

from __future__ import annotations

from scenario import Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant import story


def told(h: Harness) -> str:
    outcome = h.assistant.process(make_ticket(id="T-2001", requester="u-1003"))
    lines = story.outcome_lines(outcome, h.assistant.audit_trail("T-2001"))
    return " ".join(" ".join(lines).split())


def test_an_internal_comment_the_model_writes_itself_is_told() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    comment = {"ticket_id": "T-2001", "text": "Asked the owner.", "visibility": "internal"}
    h.llm.script("resolve", action_output("post_ticket_comment", comment), hand_back_output())

    assert "AI proposes Write a comment (internal): Asked the owner." in told(h)


def test_an_escalation_the_model_asks_for_keeps_its_reason() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        {"kind": "escalation", "reason": "No runbook fits this."},
    )

    text = told(h)

    assert "Sent to the help desk. The AI asked for a person: No runbook fits this." in text
    assert "Nothing was changed." in text


def test_a_change_is_never_called_no_change() -> None:
    h = Harness()
    h.llm.script("triage", triage_output())
    h.llm.script(
        "resolve",
        action_output("clear_temp_files", {"host": "app-test-01", "path": "/var/tmp"}),
        hand_back_output(),
    )

    assert "Nothing was changed" not in told(h)


def test_with_a_real_model_the_intro_does_not_call_the_ai_scripted() -> None:
    assert "scripted" in " ".join(story.intro("mock"))
    assert "scripted" not in " ".join(story.intro("openai"))


def test_only_the_verdict_is_coloured() -> None:
    assert story.coloured("  Rules say     STOP: no") == "  Rules say     \x1b[31mSTOP\x1b[0m: no"
    assert story.coloured('  Ticket        "STOP"') == '  Ticket        "STOP"'
