"""The data model from docs/reference/architecture-spec.md, section 2.

All models reject unknown fields, so model output with extra or misspelled keys fails
validation instead of being silently accepted.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Base for every schema: unknown fields are rejected and instances are immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Category(StrEnum):
    access = "access"
    hardware = "hardware"
    software = "software"
    network = "network"
    infrastructure = "infrastructure"
    security = "security"
    hr = "hr"
    legal = "legal"
    other = "other"


class Priority(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class Channel(StrEnum):
    email = "email"
    portal = "portal"
    chat = "chat"
    monitoring = "monitoring"


class Mode(StrEnum):
    shadow = "shadow"
    suggest = "suggest"
    act = "act"


class RiskLevel(StrEnum):
    read = "read"
    low = "low"
    medium = "medium"
    high = "high"


class RiskFlag(StrEnum):
    """Raised by the guardrails at intake."""

    injection = "injection"
    secret = "secret"


class Visibility(StrEnum):
    internal = "internal"
    public = "public"


class Ticket(StrictModel):
    id: str
    created_at: datetime
    requester: str = Field(description="Pseudonymised user ID, or 'monitoring'.")
    subject: str
    body: str = Field(description="Untrusted text.")
    channel: Channel
    language: str


class TriageResult(StrictModel):
    category: Category
    priority: Priority
    confidence: float = Field(ge=0.0, le=1.0, description="The triage confidence.")
    needs_human: bool
    rationale: str
    suggested_runbook_ids: list[str] = Field(default_factory=list)


class TicketGateOutcome(StrEnum):
    proceed = "proceed"
    escalation = "escalation"


class TicketGateDecision(StrictModel):
    outcome: TicketGateOutcome
    queue: str | None = None
    rule_id: str
    explanation: str


class RunbookChunk(StrictModel):
    chunk_id: str = Field(description="<runbook_id>#<section>")
    runbook_id: str
    title: str
    section: str
    text: str
    systems: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    owner: str
    last_reviewed: date


class ProposedAction(StrictModel):
    tool: str
    args: dict[str, Any]
    reason: str
    source_chunk_ids: list[str] = Field(default_factory=list)


class ActionTarget(StrictModel):
    """What a proposed action touches, as the action gate sees it."""

    env: str | None = None
    hosts: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)


class ActionGateOutcome(StrEnum):
    allowed = "allowed"
    approval_request = "approval_request"
    denial = "denial"


class ActionGateDecision(StrictModel):
    outcome: ActionGateOutcome
    rule_id: str
    rule_outcome: ActionGateOutcome = Field(
        description="What the rule decided before the mode ceiling; differs when capped."
    )
    capped_by_mode: bool
    explanation: str


class ApprovalStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    edited = "edited"
    timed_out = "timed_out"


class ApprovalRequest(StrictModel):
    """One proposed action held for a human decision, with everything an approver needs."""

    id: str
    ticket_id: str
    requester: str = Field(description="The ticket's requester; may never approve it.")
    ticket_summary: str = Field(description="Redacted.")
    action: ProposedAction = Field(description="Includes the model's reason and cited chunks.")
    dry_run: dict[str, Any]
    risk: RiskLevel
    triage_confidence: float
    rule_id: str = Field(description="The action-gate rule that fired.")
    created_at: datetime
    status: ApprovalStatus
    approver: str | None = Field(default=None, description="human:<id>; never the requester.")
    edited_args: dict[str, Any] | None = None
    reason: str | None = Field(default=None, description="Required for rejections.")


class ToolResult(StrictModel):
    ok: bool
    output: dict[str, Any]


class ActionRecord(StrictModel):
    """One proposed action on a ticket, with its action-gate decision and result."""

    action: ProposedAction
    decision: ActionGateDecision
    result: ToolResult | None = None
    approver: str | None = Field(default=None, description="human:<id> when a human approved it.")


class TicketOutcomeKind(StrEnum):
    """How processing stopped. Hand-back and escalation are the only endings;
    awaiting_approval means the ticket is paused on an approval request."""

    hand_back = "hand_back"
    escalation = "escalation"
    awaiting_approval = "awaiting_approval"


class TicketOutcome(StrictModel):
    ticket_id: str
    outcome: TicketOutcomeKind
    queue: str | None = None
    internal_note: str
    actions: list[ActionRecord] = Field(default_factory=list)


class AuditStep(StrEnum):
    intake = "intake"
    triage = "triage"
    ticket_gate = "ticket_gate"
    retrieval = "retrieval"
    proposal = "proposal"
    dry_run = "dry_run"
    action_gate = "action_gate"
    approval = "approval"
    tool = "tool"
    error = "error"
    outcome = "outcome"


class AuditEvent(StrictModel):
    ts: datetime
    trace_id: str
    ticket_id: str
    step: AuditStep
    mode: Mode
    actor: str = Field(description="system, llm:<model> or human:<id>")
    model: str | None = None
    prompt_version: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
