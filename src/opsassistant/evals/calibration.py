"""Triage-confidence calibration: how often triage is right at each stated confidence.

The ticket gate escalates below `min_triage_confidence`. A threshold is well chosen when
triage below it is often wrong and triage above it is almost always right; the binned
table and the CSV (for a chart) show where that is.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from opsassistant.evals.runner import CaseResult

BIN_EDGES = (0.0, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)


@dataclass(frozen=True)
class CalibrationRow:
    case_id: str
    confidence: float
    expected_category: str
    category: str
    expected_priority: str
    priority: str
    tags: str

    @property
    def correct(self) -> bool:
        """Triage is right when both the category and the priority match the labels."""
        return self.category == self.expected_category and self.priority == self.expected_priority


@dataclass(frozen=True)
class CalibrationBin:
    low: float
    high: float
    cases: int
    accuracy: float | None


def calibration_rows(results: Sequence[CaseResult]) -> list[CalibrationRow]:
    return [
        CalibrationRow(
            case_id=r.case.id,
            confidence=r.triage.confidence,
            expected_category=r.case.expected_category.value,
            category=r.triage.category.value,
            expected_priority=r.case.expected_priority.value,
            priority=r.triage.priority.value,
            tags=" ".join(r.case.tags),
        )
        for r in results
        if r.triage is not None
    ]


def calibration_bins(rows: Sequence[CalibrationRow]) -> list[CalibrationBin]:
    bins = []
    for low, high in pairwise(BIN_EDGES):
        last = high == BIN_EDGES[-1]
        inside = [r for r in rows if low <= r.confidence < high or (last and r.confidence == high)]
        accuracy = sum(r.correct for r in inside) / len(inside) if inside else None
        bins.append(CalibrationBin(low=low, high=high, cases=len(inside), accuracy=accuracy))
    return bins


def write_calibration_csv(rows: Sequence[CalibrationRow], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "case_id",
                "confidence",
                "correct",
                "expected_category",
                "category",
                "expected_priority",
                "priority",
                "tags",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r.case_id,
                    r.confidence,
                    r.correct,
                    r.expected_category,
                    r.category,
                    r.expected_priority,
                    r.priority,
                    r.tags,
                ]
            )
