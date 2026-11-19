"""The markdown scorecard: overall metrics, per-slice results and the failed cases."""

from __future__ import annotations

from pathlib import Path

from opsassistant.evals.metrics import MetricResult, Scorecard
from opsassistant.evals.runner import CaseResult, describe_actions

NOT_MEASURED = (
    "Groundedness needs an LLM judge and is only measured in real-provider runs. "
    "On the mock, the fixtures decide triage and tool choice, so the model-quality "
    "metrics are reported but not enforced."
)


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _metric_row(metric: MetricResult) -> str:
    threshold = str(metric.threshold) if metric.threshold else "none"
    return (
        f"| {metric.label} | {metric.shown_value} ({metric.detail}) | {threshold} "
        f"| {metric.status} |"
    )


def _case_output(result: CaseResult) -> list[str]:
    triage = result.triage
    lines = [
        "- Triage: "
        + (
            f"{triage.category.value} {triage.priority.value}, confidence "
            f"{triage.confidence:.2f}, needs human: {'yes' if triage.needs_human else 'no'}"
            if triage
            else "none"
        )
    ]
    outcome = result.outcome
    if outcome is None:
        lines.append("- Outcome: none")
    else:
        queue = f" to {outcome.queue}" if outcome.queue else ""
        lines.append(f"- Outcome: {outcome.outcome.value}{queue}")
    lines.append(f"- Actions: {describe_actions(result.actions)}")
    lines.append(f"- Top 3 retrieved: {', '.join(result.top_chunk_ids) or 'nothing'}")
    if outcome is not None and outcome.internal_note:
        first = outcome.internal_note.strip().splitlines()[0]
        lines.append(f"- Internal note: {first}")
    return lines


def render_summary(scorecard: Scorecard, scorecard_path: Path) -> str:
    """The short version for the terminal, ending in PASS or FAIL."""
    lines = [
        f"{m.status:<13} {m.label:<40} {m.shown_value:>5}  {m.detail}" for m in scorecard.metrics
    ]
    lines.append(
        f"{len(scorecard.failed_cases)} of {len(scorecard.results)} cases differ from their labels."
    )
    lines.append(f"Scorecard: {scorecard_path}")
    lines.append("PASS" if scorecard.passed else f"FAIL: missed {', '.join(scorecard.misses)}")
    return "\n".join(lines)


def render_markdown(scorecard: Scorecard, dataset: str) -> str:
    verdict = "PASS" if scorecard.passed else f"FAIL (missed: {', '.join(scorecard.misses)})"
    lines = [
        f"# Evaluation scorecard: {scorecard.provider}",
        "",
        f"Dataset: `{dataset}`, {len(scorecard.results)} cases, act mode. Result: **{verdict}**",
        "",
        "## Metrics",
        "",
        "| Metric | Value | Threshold | Status |",
        "|---|---|---|---|",
    ]
    lines += [_metric_row(m) for m in scorecard.metrics]
    lines += [
        f"| Latency p50 / p95 | {scorecard.latency_p50_ms:.0f} / "
        f"{scorecard.latency_p95_ms:.0f} ms | none | report only |",
        f"| Tokens per ticket | {scorecard.tokens_per_ticket:.0f} | none | report only |",
        f"| Cost per 100 tickets | ${scorecard.cost_per_100_tickets:.4f} | none | report only |",
        "",
        NOT_MEASURED,
        "",
        "## Per slice",
        "",
        "A case can be in more than one slice.",
        "",
        "| Slice | Cases | Passed | Ticket outcome | Actions | Recall@3 |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {s.name} | {s.cases} | {s.passed} | {_number(s.outcome_accuracy)} | "
        f"{_number(s.action_accuracy)} | {_number(s.retrieval_recall)} |"
        for s in scorecard.slices
    ]
    lines += ["", "## Failed cases", ""]
    failed = scorecard.failed_cases
    if not failed:
        lines.append("None.")
    for result in failed:
        case = result.case
        lines += [
            f"### {case.id} ({', '.join(case.tags)})",
            "",
            f"{case.ticket.subject}",
            "",
            *(f"- {failure}" for failure in result.failures),
            "",
            "Output:",
            "",
            *_case_output(result),
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"
