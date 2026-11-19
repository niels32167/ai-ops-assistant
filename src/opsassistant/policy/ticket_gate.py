"""The ticket gate. A stub that always proceeds; the real rules come in issue 02."""

from __future__ import annotations

from opsassistant.models import TicketGateDecision, TicketGateOutcome, TriageResult
from opsassistant.policy.config import PolicyConfig


def decide(triage: TriageResult, policy: PolicyConfig) -> TicketGateDecision:
    return TicketGateDecision(
        outcome=TicketGateOutcome.proceed,
        rule_id="proceed",
        explanation="Ticket gate stub: every ticket proceeds.",
    )
