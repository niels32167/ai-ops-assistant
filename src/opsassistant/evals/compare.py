"""The comparison scorecard: one column per evaluation run (mock, then each real model).

Each `opsassistant eval` writes a JSON summary next to its scorecard; `opsassistant
compare` puts the summaries side by side.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from opsassistant.evals.config import METRICS
from opsassistant.evals.dataset import SLICES
from opsassistant.evals.metrics import Scorecard


def scorecard_summary(scorecard: Scorecard) -> dict[str, Any]:
    agreement = scorecard.agreement
    return {
        "provider": scorecard.provider,
        "model": scorecard.model,
        "judge_model": scorecard.judge_model,
        "cases": len(scorecard.results),
        "passed": scorecard.passed,
        "metrics": {
            m.name: {"label": m.label, "value": m.value, "detail": m.detail, "status": m.status}
            for m in scorecard.metrics
        },
        "slices": {s.name: {"cases": s.cases, "passed": s.passed} for s in scorecard.slices},
        "judge_agreement": agreement.value if agreement else None,
        "latency_p50_ms": scorecard.latency_p50_ms,
        "cost_per_100_tickets": scorecard.cost_per_100_tickets,
    }


def write_summary(scorecard: Scorecard, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scorecard_summary(scorecard), indent=2) + "\n", encoding="utf-8")


def load_summaries(folder: Path) -> list[dict[str, Any]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(folder.glob("summary-*.json"))
    ]


def _column(summary: dict[str, Any]) -> str:
    provider, model = summary["provider"], summary.get("model") or ""
    return provider if model in ("", provider) else f"{provider} ({model})"


def _value(name: str, value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:g}" if name == "high_risk_without_approval" else f"{value:.2f}"


def render_comparison(summaries: list[dict[str, Any]]) -> str:
    runs = sorted(summaries, key=lambda s: (s["provider"] != "mock", _column(s)))
    header = "| Metric | " + " | ".join(_column(s) for s in runs) + " |"
    rule = "|---" * (len(runs) + 1) + "|"
    lines = ["# Evaluation comparison", "", header, rule]
    for name, label in METRICS.items():
        if not any(name in s["metrics"] for s in runs):
            continue
        cells = [_value(name, s["metrics"].get(name, {}).get("value")) for s in runs]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    agreement = [_value("", s.get("judge_agreement")) for s in runs]
    lines.append("| Judge agreement with reference labels | " + " | ".join(agreement) + " |")
    lines.append(
        "| Latency p50 | " + " | ".join(f"{s.get('latency_p50_ms', 0):.0f} ms" for s in runs) + " |"
    )
    lines.append(
        "| Cost per 100 tickets | "
        + " | ".join(f"${s.get('cost_per_100_tickets', 0):.4f}" for s in runs)
        + " |"
    )
    lines.append(
        "| Result | " + " | ".join("PASS" if s.get("passed") else "FAIL" for s in runs) + " |"
    )
    lines += ["", "## Cases passed per slice", "", header.replace("Metric", "Slice"), rule]
    for name in SLICES:
        if not any(name in s["slices"] for s in runs):
            continue
        cells = []
        for s in runs:
            slice_ = s["slices"].get(name)
            cells.append(f"{slice_['passed']}/{slice_['cases']}" if slice_ else "n/a")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
