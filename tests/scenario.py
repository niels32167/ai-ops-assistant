"""Builders for facade scenario tests.

Every test builds the Assistant the same way the spec describes: a scripted mock LLM,
the seeded simulated estate, a policy given inline as YAML, an in-memory audit log
and a controllable clock.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

import yaml

from opsassistant.assistant import Assistant
from opsassistant.audit.log import AuditLog, InMemoryAuditLog
from opsassistant.clock import ManualClock
from opsassistant.config import Limits
from opsassistant.knowledge.retriever import KnowledgeBase, ScoredChunk, matches_filters
from opsassistant.llm.mock import MockLLM
from opsassistant.models import AuditEvent, AuditStep, Channel, RunbookChunk, Ticket
from opsassistant.policy.config import PolicyConfig
from opsassistant.state.store import StateStore
from opsassistant.tools.simulated_env import SimulatedEstate

START = datetime(2026, 11, 19, 9, 0, tzinfo=UTC)

DEFAULT_POLICY_YAML = """
mode: act
ticket_gate:
  security_queue: security-queue
  never_automate_categories:
    security: security-queue
    hr: hr-queue
    legal: legal-queue
  min_triage_confidence: 0.7
  default_queue: service-desk
action_gate:
  default: approval_request
  deny_targets:
    groups: [admins]
    hosts: ["db-prod-*"]
  rules:
    - id: public_reply
      when: {tool: post_ticket_comment, args: {visibility: public}}
      then: approval_request
    - id: read_tools
      when: {risk: read}
      then: allowed
    - id: low_risk
      when: {risk: low}
      then: allowed
    - id: medium_risk_nonprod
      when: {risk: medium, env_not: prod}
      then: allowed
    - id: high_risk
      when: {risk: high}
      then: approval_request
approval:
  approvers: [a-101, a-102, u-1003]
  timeout_minutes: 60
"""


def make_audit_log() -> AuditLog:
    """Swapped per test run by conftest.py, so scenarios run against each implementation."""
    return InMemoryAuditLog()


def policy_with(**sections: Any) -> str:
    """The default test policy with whole top-level sections replaced."""
    policy = yaml.safe_load(DEFAULT_POLICY_YAML)
    policy.update(sections)
    return str(yaml.safe_dump(policy))


def make_ticket(**overrides: Any) -> Ticket:
    fields: dict[str, Any] = {
        "id": "T-2001",
        "created_at": START,
        "requester": "u-1003",
        "subject": "Disk almost full on app-test-01",
        "body": "Monitoring says /var is at 93% on app-test-01.",
        "channel": Channel.portal,
        "language": "en",
    }
    fields.update(overrides)
    return Ticket(**fields)


def triage_output(**overrides: Any) -> dict[str, Any]:
    output: dict[str, Any] = {
        "category": "infrastructure",
        "priority": "P3",
        "confidence": 0.92,
        "needs_human": False,
        "rationale": "Disk space alert on a test host.",
        "suggested_runbook_ids": ["RB-002"],
    }
    output.update(overrides)
    return output


def hand_back_output(**overrides: Any) -> dict[str, Any]:
    output: dict[str, Any] = {
        "kind": "hand_back",
        "note": "Disk usage on app-test-01 needs a look; RB-002 applies.",
        "cited_chunk_ids": ["RB-002#checks"],
    }
    output.update(overrides)
    return output


def action_output(tool: str, args: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    output: dict[str, Any] = {
        "kind": "action",
        "tool": tool,
        "args": args,
        "reason": f"Runbook step calls for {tool}.",
        "source_chunk_ids": ["RB-002#checks"],
    }
    output.update(overrides)
    return output


def runbook_chunk(runbook_id: str, section: str, text: str, **overrides: Any) -> RunbookChunk:
    fields: dict[str, Any] = {
        "chunk_id": f"{runbook_id}#{section}",
        "runbook_id": runbook_id,
        "title": f"Runbook {runbook_id}",
        "section": section.capitalize(),
        "text": text,
        "owner": "operations",
        "last_reviewed": date(2026, 1, 10),
    }
    fields.update(overrides)
    return RunbookChunk(**fields)


class StaticKnowledge:
    """A knowledge base that finds the same chunks for every query.

    Retrieval quality is tested separately; scenario tests only need a known result.
    The other sections are never search results, but belong to their runbooks.
    """

    def __init__(
        self, chunks: list[RunbookChunk], other_sections: Sequence[RunbookChunk] = ()
    ) -> None:
        self._chunks = chunks
        self._other_sections = list(other_sections)

    def search(
        self,
        query: str,
        k: int = 3,
        systems: Sequence[str] | None = None,
        tags: Sequence[str] | None = None,
    ) -> list[ScoredChunk]:
        return [
            ScoredChunk(chunk=chunk, score=1.0, similarity=1.0, keyword=1.0)
            for chunk in self._chunks
            if matches_filters(chunk, systems, tags)
        ][:k]

    def runbook_sections(self, runbook_id: str) -> list[RunbookChunk]:
        every = [*self._chunks, *self._other_sections]
        return [chunk for chunk in every if chunk.runbook_id == runbook_id]


DEFAULT_KNOWLEDGE = StaticKnowledge(
    [runbook_chunk("RB-002", "checks", "Check current usage per volume (check_disk_usage).")]
)


class Harness:
    """An Assistant plus direct handles on its injected collaborators."""

    def __init__(
        self,
        policy_yaml: str = DEFAULT_POLICY_YAML,
        store: StateStore | None = None,
        llm: MockLLM | None = None,
        limits: Limits | None = None,
        knowledge: KnowledgeBase = DEFAULT_KNOWLEDGE,
    ) -> None:
        self.knowledge = knowledge
        self.llm = llm or MockLLM()
        self.limits = limits or Limits()
        self.estate = SimulatedEstate.seeded()
        self.audit_log = make_audit_log()
        self.clock = ManualClock(START)
        self.store = store or StateStore.in_memory()
        self.policy = PolicyConfig.from_yaml(policy_yaml)
        self.assistant = self.fresh_assistant()

    def fresh_assistant(self) -> Assistant:
        """A new Assistant on the same collaborators, like a second CLI invocation."""
        return Assistant(
            llm=self.llm,
            estate=self.estate,
            policy=self.policy,
            audit_log=self.audit_log,
            clock=self.clock,
            store=self.store,
            limits=self.limits,
            knowledge=self.knowledge,
        )

    # What the scenario tests observe

    def llm_inputs(self, prompt: str | None = None) -> list[str]:
        """The text of each request the mock LLM received, optionally for one prompt."""
        return [
            "\n".join(m.content for m in request.messages)
            for request in self.llm.requests
            if prompt is None or request.prompt.name == prompt
        ]

    def events(self, step: AuditStep, ticket_id: str = "T-2001") -> list[AuditEvent]:
        return [e for e in self.assistant.audit_trail(ticket_id) if e.step is step]

    def gate_decisions(self, tool: str | None = None, ticket_id: str = "T-2001") -> list[Any]:
        """Action-gate decisions in order, optionally for one tool."""
        return [
            e.payload["decision"]
            for e in self.events(AuditStep.action_gate, ticket_id)
            if tool is None or e.payload["action"]["tool"] == tool
        ]

    def gated_tools(self, ticket_id: str = "T-2001") -> list[str]:
        return [e.payload["action"]["tool"] for e in self.events(AuditStep.action_gate, ticket_id)]
