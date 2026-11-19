"""The evaluation suite (ADR-0006): run labelled cases through the facade and score them."""

from __future__ import annotations

from collections.abc import Callable

from opsassistant.audit.log import AuditLog, InMemoryAuditLog
from opsassistant.evals.config import EvalConfig
from opsassistant.evals.dataset import EvalCase, fixtures
from opsassistant.evals.metrics import Scorecard, score
from opsassistant.evals.runner import run_cases
from opsassistant.knowledge.retriever import KnowledgeBase
from opsassistant.llm.interface import LLMAdapter
from opsassistant.llm.mock import FixtureLLM
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import ToolRegistry


def evaluate(
    cases: list[EvalCase],
    *,
    config: EvalConfig,
    knowledge: KnowledgeBase,
    policy: PolicyConfig,
    provider: str = "mock",
    llm: LLMAdapter | None = None,
    tools: ToolRegistry | None = None,
    new_audit_log: Callable[[], AuditLog] = InMemoryAuditLog,
) -> Scorecard:
    """Run every case and score the results. Without an ``llm`` the mock answers from
    the cases' fixtures."""
    results = run_cases(
        cases,
        config=config,
        llm=llm or FixtureLLM(fixtures(cases)),
        knowledge=knowledge,
        policy=policy,
        tools=tools,
        new_audit_log=new_audit_log,
    )
    return score(results, config, provider)
