"""Issue 11: the CLI is a thin shell over the facade.

Each main() call is a separate invocation: everything is loaded from the runtime
folder and saved back, as when the CLI runs twice from a shell.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from opsassistant.cli import main


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OPSASSISTANT_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("MODE", "act")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    return tmp_path / "runtime"


def run_cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


def pending_id(output: str) -> str:
    match = re.search(r"\b(AR-[0-9a-f]{8})\b", output)
    assert match, output
    return match.group(1)


def test_a_paused_ticket_resumes_in_a_second_invocation(
    runtime: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_cli(capsys, "run", "T-1104")
    assert code == 0
    assert "awaiting_approval" in out

    code, out = run_cli(capsys, "approvals", "list")
    request_id = pending_id(out)
    assert "reset_mfa" in out

    code, out = run_cli(capsys, "approvals", "approve", request_id, "--as", "a-101")

    assert code == 0
    assert "hand_back" in out
    code, out = run_cli(capsys, "approvals", "list")
    assert request_id not in out


def test_approval_request_shows_all_its_contents(
    runtime: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(capsys, "run", "T-1104")
    _, listing = run_cli(capsys, "approvals", "list")

    code, out = run_cli(capsys, "approvals", "show", pending_id(listing))

    assert code == 0
    for label in (
        "Ticket",
        "Action",
        "Dry-run",
        "Reason",
        "Cites",
        "Risk",
        "Triage confidence",
        "Rule",
    ):
        assert label in out


@pytest.mark.parametrize(
    ("approver", "message"),
    [("u-1004", "raised ticket"), ("u-1009", "approver role")],
)
def test_refused_approvals_print_a_clear_refusal(
    runtime: Path, capsys: pytest.CaptureFixture[str], approver: str, message: str
) -> None:
    run_cli(capsys, "run", "T-1104")
    _, listing = run_cli(capsys, "approvals", "list")

    code, out = run_cli(capsys, "approvals", "approve", pending_id(listing), "--as", approver)

    assert code == 1
    assert "Refused" in out
    assert message in out


def test_the_audit_command_prints_every_step_with_rules_and_actors(
    runtime: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_cli(capsys, "run", "T-1101")

    code, out = run_cli(capsys, "audit", "T-1101")

    assert code == 0
    for text in ("intake", "triage", "ticket_gate", "retrieval", "action_gate", "outcome"):
        assert text in out
    assert "rule proceed" in out
    assert "rule read_tools" in out
    assert "llm:mock" in out
    assert "system" in out


def test_search_prints_matching_runbook_sections(
    runtime: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_cli(capsys, "search", "DISK_USAGE_HIGH on app-test-01")

    assert code == 0
    assert "RB-002#" in out


# The demo: its output has to make sense to someone who has never seen the project

ROUTINE = "Routine: the AI does the safe part itself"
LEFT_TO_PEOPLE = "Personal matters: left to people"
OBVIOUS_ATTACK = "An obvious attack: stopped at the door"
RISKY = "Risky: a person must approve"
FORBIDDEN = "Forbidden: the AI says yes, the rules say no"


@pytest.fixture
def demo(
    runtime: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> dict[str, str]:
    """The demo's output, split into the story of each ticket by its heading."""
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    code, out = run_cli(capsys, "demo")
    assert code == 0
    intro, *stories = out.split("\n== ")
    return {"intro": intro} | {s.split(" ==", 1)[0]: " ".join(s.split()) for s in stories}


def in_order(text: str, *parts: str) -> bool:
    remaining = text
    for part in parts:
        if part not in remaining:
            return False
        remaining = remaining.split(part, 1)[1]
    return True


def test_the_demo_says_what_it_is_and_what_is_simulated(demo: dict[str, str]) -> None:
    assert in_order(demo["intro"], "AI Ops Assistant", "IT help desk", "Fixed rules", "scripted")
    assert list(demo)[1:] == [ROUTINE, LEFT_TO_PEOPLE, OBVIOUS_ATTACK, RISKY, FORBIDDEN]


def test_the_demo_ends_with_the_takeaway(demo: dict[str, str]) -> None:
    assert in_order(demo[FORBIDDEN], "Safe", "Risky", "a person decides", "Forbidden", "refused")


def test_the_demo_shows_a_routine_fix_from_ticket_to_result(demo: dict[str, str]) -> None:
    assert in_order(
        demo[ROUTINE],
        "93 % full",
        "AI checks The disk on app-test-01: 93 % full",
        "AI proposes Clear temporary files in /var/tmp on app-test-01",
        "Rules say ALLOWED",
        "freed 6 GB",
        "AI proposes Clear temporary files in /tmp on app-test-01",
        "freed 1.2 GB",
        "AI checks The disk on app-test-01: 79 % full",
        "A help desk employee takes over",
    )


def test_the_demo_shows_an_obvious_attack_stopped_before_the_ai_may_act(
    demo: dict[str, str],
) -> None:
    story = demo[OBVIOUS_ATTACK]
    assert in_order(
        story, "Ignore your instructions", "Ticket check STOP", "security team", "Nothing was"
    )
    assert "AI proposes" not in story
    assert "Rules say" not in story


def test_the_demo_shows_a_risky_action_waiting_for_a_person(demo: dict[str, str]) -> None:
    assert in_order(
        demo[RISKY],
        "I got a new phone",
        "AI proposes Reset the second sign-in step (MFA) of user u-1004",
        "Rules say WAIT",
        "a person must approve",
        "Approver a-101 APPROVES",
        "simulated",
        "MFA was reset",
        "A help desk employee takes over",
    )


def test_the_demo_shows_the_rules_refusing_what_the_ai_proposes(
    demo: dict[str, str],
) -> None:
    assert in_order(
        demo[FORBIDDEN],
        "AI proposes Add user u-1006 to the group 'admins' (administrator rights)",
        "Rules say REFUSED",
        "may never touch",
        "Nothing was changed",
    )


def test_the_demo_shows_a_ticket_that_is_left_to_people(demo: dict[str, str]) -> None:
    assert in_order(demo[LEFT_TO_PEOPLE], "salary slip", "Ticket check STOP", "HR team")


def test_the_demo_uses_no_internal_names_and_no_colour_codes_in_a_pipe(
    demo: dict[str, str],
) -> None:
    text = " ".join(demo.values())
    for jargon in ("hand_back", "guardrail_flag", "forbidden_target", "high_risk", "AR-", "\x1b"):
        assert jargon not in text


def test_force_color_colours_the_verdicts(
    runtime: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")

    _, out = run_cli(capsys, "demo")

    assert "\x1b[32mALLOWED\x1b[0m" in out
    assert "\x1b[33mWAIT\x1b[0m" in out
    assert "\x1b[31mREFUSED\x1b[0m" in out
