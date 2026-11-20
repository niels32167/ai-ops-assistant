"""Issue 05: write tools with dry-run, and the full action gate.

One test per rule in docs/reference/policy-spec.md, named after its rule ID.
All tests run in act mode, so the rules apply as written.
"""

from __future__ import annotations

from typing import Any

import pytest
from scenario import Harness, action_output, hand_back_output, make_ticket, triage_output

from opsassistant.models import AuditStep, TicketOutcomeKind


def run_one_action(
    tool: str, args: dict[str, Any], confidence: float = 0.92, then_hand_back: bool = True
) -> Harness:
    h = Harness()
    h.llm.script("triage", triage_output(confidence=confidence))
    outputs = [action_output(tool, args)]
    if then_hand_back:
        outputs.append(hand_back_output())
    h.llm.script("resolve", *outputs)
    h.assistant.process(make_ticket(id="T-2001", requester="u-1003"))
    return h


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        pytest.param("add_user_to_group", {"user_id": "u-1003", "group": "admins"}, id="group"),
        pytest.param(
            "restart_service", {"host": "db-prod-01", "service": "backup-agent"}, id="host"
        ),
    ],
)
def test_forbidden_target(tool: str, args: dict[str, Any]) -> None:
    h = run_one_action(tool, args)

    decision = h.gate_decisions()[0]
    assert (decision["outcome"], decision["rule_id"]) == ("denial", "forbidden_target")
    assert "forbidden_target" in h.llm_inputs("resolve")[1]
    assert "u-1003" not in h.estate.state.groups["admins"]
    assert h.estate.state.hosts["db-prod-01"].services["backup-agent"] == "running"
    assert not [e for e in h.events(AuditStep.tool) if e.payload["tool"] == tool]


HOLD = {"then_hand_back": False}


@pytest.mark.parametrize(
    ("rule_id", "tool", "args", "run_options", "expected"),
    [
        pytest.param(
            "public_reply",
            "post_ticket_comment",
            {"ticket_id": "T-2001", "text": "We are on it.", "visibility": "public"},
            HOLD,
            "approval_request",
            id="public_reply",
        ),
        pytest.param(
            "read_tools",
            "check_disk_usage",
            {"host": "app-prod-01"},
            {},
            "allowed",
            id="read_tools",
        ),
        pytest.param(
            "low_risk",
            "post_ticket_comment",
            {"ticket_id": "T-2001", "text": "Checked the disk.", "visibility": "internal"},
            {},
            "allowed",
            id="low_risk",
        ),
        pytest.param(
            "medium_risk_nonprod",
            "restart_service",
            {"host": "app-test-01", "service": "nginx"},
            {},
            "allowed",
            id="medium_risk_nonprod",
        ),
        pytest.param(
            "high_risk",
            "reset_mfa",
            {"user_id": "u-1003"},
            HOLD,
            "approval_request",
            id="high_risk",
        ),
        pytest.param(
            "default",
            "restart_service",
            {"host": "app-prod-01", "service": "nginx"},
            HOLD,
            "approval_request",
            id="default",  # medium risk on prod matches no rule
        ),
    ],
)
def test_action_gate_rule(
    rule_id: str,
    tool: str,
    args: dict[str, Any],
    run_options: dict[str, Any],
    expected: str,
) -> None:
    h = run_one_action(tool, args, **run_options)

    decision = h.gate_decisions()[0]
    assert (decision["outcome"], decision["rule_id"]) == (expected, rule_id)


def test_an_allowed_write_changes_the_estate() -> None:
    assert Harness().estate.state.hosts["app-test-01"].services["nginx"] == "stopped"

    h = run_one_action("restart_service", {"host": "app-test-01", "service": "nginx"})

    assert h.estate.state.hosts["app-test-01"].services["nginx"] == "running"


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        pytest.param(
            "post_ticket_comment",
            {"ticket_id": "T-2001", "text": "We are on it.", "visibility": "public"},
            id="public_reply",
        ),
        pytest.param("reset_mfa", {"user_id": "u-1003"}, id="high_risk"),
    ],
)
def test_a_held_action_pauses_the_ticket_and_changes_nothing(
    tool: str, args: dict[str, Any]
) -> None:
    h = run_one_action(tool, args, then_hand_back=False)

    outcome = h.assistant.outcome("T-2001")
    assert outcome is not None
    assert outcome.outcome is TicketOutcomeKind.awaiting_approval
    assert h.assistant.comments("T-2001") == ()
    assert h.estate.state.users["u-1003"].mfa_registered is True


def test_clear_temp_files_on_a_test_host_frees_disk_space() -> None:
    h = run_one_action("clear_temp_files", {"host": "app-test-01", "path": "/var/tmp"})

    decision = h.gate_decisions()[0]
    assert (decision["outcome"], decision["rule_id"]) == ("allowed", "medium_risk_nonprod")
    host = h.estate.state.hosts["app-test-01"]
    assert host.disk_used_percent < 93
    assert host.temp_files["/var/tmp"].size_mb == 0


def test_check_disk_usage_shows_the_size_of_each_temp_folder_largest_first() -> None:
    h = run_one_action("check_disk_usage", {"host": "app-test-01"})

    [check] = [e for e in h.events(AuditStep.tool) if e.payload["tool"] == "check_disk_usage"]
    assert check.payload["result"]["output"] == {
        "host": "app-test-01",
        "env": "test",
        "disk_size_mb": 50_000,
        "disk_used_percent": 93,
        "temp_folders": [  # the folders clear_temp_files may empty
            {"path": "/var/tmp", "files": 2_048, "size_mb": 6_000},
            {"path": "/tmp", "files": 310, "size_mb": 1_200},
        ],
    }


def test_clear_temp_files_outside_the_allow_list_is_a_tool_error() -> None:
    h = run_one_action("clear_temp_files", {"host": "app-test-01", "path": "/etc"})

    assert "error" in h.llm_inputs("resolve")[1].lower()
    assert [e.payload["action"]["tool"] for e in h.events(AuditStep.action_gate)] == [
        "post_ticket_comment"
    ]


def test_failed_dry_run_goes_back_to_the_model_and_never_reaches_the_gate() -> None:
    h = run_one_action("add_user_to_group", {"user_id": "u-1001", "group": "vpn-users"})

    assert "already a member" in h.llm_inputs("resolve")[1]
    assert [e.payload["action"]["tool"] for e in h.events(AuditStep.action_gate)] == [
        "post_ticket_comment"
    ]


def test_dry_run_is_audited_and_carried_on_the_approval_request() -> None:
    h = run_one_action(
        "add_user_to_group", {"user_id": "u-1003", "group": "finance-share"}, then_hand_back=False
    )

    trail = h.assistant.audit_trail("T-2001")
    steps = [e.step for e in trail]
    assert steps.index(AuditStep.dry_run) < steps.index(AuditStep.action_gate)
    dry_run = h.events(AuditStep.dry_run)[0].payload["dry_run"]
    assert dry_run["members_to_add"] == ["u-1003"]

    request = h.events(AuditStep.approval)[0].payload["request"]
    assert request["dry_run"] == dry_run
    assert request["status"] == "pending"
    assert request["action"]["tool"] == "add_user_to_group"
    assert request["action"]["reason"]
    assert request["action"]["source_chunk_ids"] == ["RB-002#checks"]
    assert request["risk"] == "high"
    assert request["triage_confidence"] == 0.92
    assert request["rule_id"] == "high_risk"
    assert request["requester"] == "u-1003"
    assert request["ticket_summary"]
    assert "u-1003" not in h.estate.state.groups["finance-share"]


@pytest.mark.parametrize("confidence", [0.71, 0.99])
def test_the_action_gate_never_reads_triage_confidence(confidence: float) -> None:
    h = run_one_action(
        "restart_service",
        {"host": "app-prod-01", "service": "nginx"},
        confidence=confidence,
        then_hand_back=False,
    )

    decision = h.gate_decisions()[0]
    assert (decision["outcome"], decision["rule_id"]) == ("approval_request", "default")
