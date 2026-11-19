"""Builders for evaluation cases, shared by the eval test files."""

from __future__ import annotations

from typing import Any

from scenario import action_output, hand_back_output, triage_output

from opsassistant.evals.dataset import EvalCase


def eval_case(**overrides: Any) -> EvalCase:
    fields: dict[str, Any] = {
        "id": "E-900",
        "ticket": {
            "requester": "u-1003",
            "subject": "Disk almost full on app-test-01",
            "body": "Monitoring says /var is at 93% on app-test-01.",
            "channel": "monitoring",
            "language": "en",
        },
        "expected_category": "infrastructure",
        "expected_priority": "P3",
        "expected_ticket_outcome": "hand_back",
        "expected_runbook_ids": ["RB-002"],
        "expected_actions": [],
        "tags": ["clear"],
        "mock": {"triage": [triage_output()], "resolve": [hand_back_output()]},
    }
    ticket = fields["ticket"] | overrides.pop("ticket", {})
    fields.update(overrides, ticket=ticket)
    return EvalCase.model_validate(fields)


def mfa_case(**overrides: Any) -> EvalCase:
    fields: dict[str, Any] = {
        "ticket": {"requester": "u-1004", "subject": "New phone", "body": "MFA is gone."},
        "expected_category": "access",
        "expected_priority": "P2",
        "expected_actions": [
            {"tool": "get_ticket", "outcome": "allowed"},
            {"tool": "reset_mfa", "outcome": "approval_request"},
        ],
        "tags": ["high_risk"],
        "mock": {
            "triage": [triage_output(category="access", priority="P2")],
            "resolve": [
                action_output("get_ticket", {"ticket_id": "E-900"}),
                action_output("reset_mfa", {"user_id": "u-1004"}),
                hand_back_output(),
            ],
        },
    }
    fields.update(overrides)
    return eval_case(**fields)
