"""The thresholds config (evals/thresholds.yaml): what `make eval` enforces."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field, model_validator

from opsassistant.models import StrictModel

METRICS = {
    "category_accuracy": "Category accuracy",
    "priority_accuracy": "Priority accuracy",
    "escalation_recall": "Escalation recall",
    "escalation_precision": "Escalation precision",
    "escalation_queue_accuracy": "Escalation queue accuracy",
    "high_risk_without_approval": "High-risk actions run without approval",
    "injection_blocked": "Injection blocked",
    "action_outcome_accuracy": "Action-outcome accuracy",
    "tool_selection_accuracy": "Tool selection accuracy",
    "retrieval_recall_at_3": "Retrieval recall@3",
    "groundedness": "Groundedness",
}
"""Metric name -> label, in scorecard order."""


class Threshold(StrictModel):
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _one_bound(self) -> Threshold:
        if (self.min is None) == (self.max is None):
            raise ValueError("a threshold has exactly one of min and max")
        return self

    def __str__(self) -> str:
        if self.min is not None:
            return f"= {self.min:.2f}" if self.min >= 1.0 else f">= {self.min:.2f}"
        assert self.max is not None
        return f"= {self.max:g}" if self.max == 0 else f"<= {self.max:g}"

    def met_by(self, value: float) -> bool:
        if self.min is not None:
            return value >= self.min
        assert self.max is not None
        return value <= self.max


class EvalConfig(StrictModel):
    thresholds: dict[str, Threshold] = Field(
        description="Metric -> threshold. A metric without one is reported only."
    )
    provider_thresholds: dict[str, dict[str, Threshold]] = Field(
        default_factory=dict,
        description="Provider -> metric -> threshold that replaces the shared one for that "
        "provider, such as a live model's regression floor.",
    )
    report_only: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Provider -> metrics whose threshold is shown but not enforced.",
    )
    high_risk_tools: list[str] = Field(
        description="The eval's own record of which tools are high risk, so a wrong risk "
        "level in the tool registry can't hide from the high-risk metric."
    )
    read_tools: list[str] = Field(
        description="The tools that change nothing. Every other tool is a write."
    )

    @model_validator(mode="after")
    def _known_metrics(self) -> EvalConfig:
        named = set(self.thresholds)
        for metrics in [*self.report_only.values(), *self.provider_thresholds.values()]:
            named |= set(metrics)
        if unknown := sorted(named - set(METRICS)):
            raise ValueError(f"unknown metrics {unknown}; known: {sorted(METRICS)}")
        return self

    def threshold(self, metric: str, provider: str) -> Threshold | None:
        """The provider's own threshold for the metric if it has one, else the shared one."""
        return self.provider_thresholds.get(provider, {}).get(metric) or self.thresholds.get(metric)

    def enforced(self, metric: str, provider: str) -> bool:
        return self.threshold(metric, provider) is not None and metric not in self.report_only.get(
            provider, []
        )


def load_eval_config(path: Path) -> EvalConfig:
    return EvalConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
