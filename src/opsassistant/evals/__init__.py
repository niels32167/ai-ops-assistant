"""The evaluation suite (ADR-0006): run labelled cases through the facade and score them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from opsassistant.audit.log import AuditLog, InMemoryAuditLog
from opsassistant.evals.config import EvalConfig
from opsassistant.evals.dataset import EvalCase, fixtures
from opsassistant.evals.judge import Judge
from opsassistant.evals.labels import LabelledNote, measure_agreement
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
    judge: Judge | None = None,
    labels: list[LabelledNote] | None = None,
    new_audit_log: Callable[[], AuditLog] = InMemoryAuditLog,
) -> Scorecard:
    """Run every case and score the results. Without an ``llm`` the mock answers from
    the cases' fixtures. With a ``judge``, every hand-back note is judged for
    groundedness, and the judge is checked against the human ``labels``."""
    answering = llm or FixtureLLM(fixtures(cases))
    results = run_cases(
        cases,
        config=config,
        llm=answering,
        knowledge=knowledge,
        policy=policy,
        tools=tools,
        new_audit_log=new_audit_log,
    )
    agreement = None
    if judge is not None:
        results = [
            replace(r, groundedness=judge(r.hand_back, r.case.id)) if r.hand_back else r
            for r in results
        ]
        agreement = measure_agreement(judge, labels or [])
    return score(
        results,
        config,
        provider,
        model=answering.model,
        judge_model=judge.model if judge else None,
        agreement=agreement,
    )
