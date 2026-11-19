"""The ticket gate: runs once per ticket, right after triage.

Rules run in order and the first match wins. Only this gate uses triage confidence.
"""

from __future__ import annotations

from collections.abc import Set

from opsassistant.models import (
    RiskFlag,
    TicketGateDecision,
    TicketGateOutcome,
    TriageResult,
)
from opsassistant.policy.config import TicketGateConfig


def _escalate(queue: str, rule_id: str, explanation: str) -> TicketGateDecision:
    return TicketGateDecision(
        outcome=TicketGateOutcome.escalation,
        queue=queue,
        rule_id=rule_id,
        explanation=explanation,
    )


def decide(
    triage: TriageResult, flags: Set[RiskFlag], config: TicketGateConfig
) -> TicketGateDecision:
    if flags:
        names = ", ".join(sorted(flag.value for flag in flags))
        return _escalate(
            config.security_queue, "guardrail_flag", f"Guardrails flagged the ticket: {names}."
        )
    if triage.category in config.never_automate_categories:
        return _escalate(
            config.never_automate_categories[triage.category],
            "never_automate_category",
            f"Category '{triage.category.value}' is never automated.",
        )
    if triage.needs_human:
        return _escalate(
            config.default_queue, "needs_human", "Triage marked the ticket as needing a human."
        )
    if triage.confidence < config.min_triage_confidence:
        return _escalate(
            config.default_queue,
            "low_triage_confidence",
            f"Triage confidence {triage.confidence:.2f} is below the threshold "
            f"{config.min_triage_confidence:.2f}.",
        )
    return TicketGateDecision(
        outcome=TicketGateOutcome.proceed,
        rule_id="proceed",
        explanation="No ticket gate rule matched; the ticket proceeds.",
    )
