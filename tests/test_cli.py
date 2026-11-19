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
