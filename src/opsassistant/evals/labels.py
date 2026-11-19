"""Human groundedness labels, used to check the judge before trusting it.

A live run exports the hand-back notes of the cases tagged `human_label` to a JSON Lines
file (evals/labels/groundedness.jsonl). A person sets `human_grounded` to true or false
on each. Later runs judge those stored notes again and report how often the judge agrees.
The stored note is what was labelled, so a new run never overwrites an entry.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import Field

from opsassistant.evals.judge import Agreement, HandBackNote, Judge
from opsassistant.models import StrictModel

if TYPE_CHECKING:
    from opsassistant.evals.metrics import Scorecard

LABEL_TAG = "human_label"


class LabelledNote(StrictModel):
    case_id: str
    model: str = Field(description="The model that wrote the note.")
    ticket: str = Field(default="", description="The redacted ticket the model read.")
    note: str
    cited_chunk_ids: list[str]
    tool_results: list[dict[str, Any]]
    human_grounded: bool | None = Field(
        default=None, description="Set by a person: is every claim supported? null = not yet."
    )
    human_comment: str = ""

    def to_note(self) -> HandBackNote:
        return HandBackNote(
            note=self.note,
            cited_chunk_ids=self.cited_chunk_ids,
            tool_results=self.tool_results,
            ticket=self.ticket,
        )


def load_labels(path: Path) -> list[LabelledNote]:
    if not path.exists():
        return []
    return [
        LabelledNote.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def export_labels(scorecard: Scorecard, path: Path) -> int:
    """Add the marked cases' notes that the file doesn't hold yet. Returns how many."""
    labels = load_labels(path)
    known = {label.case_id for label in labels}
    added = [
        LabelledNote(
            case_id=result.case.id,
            model=scorecard.model,
            ticket=result.hand_back.ticket,
            note=result.hand_back.note,
            cited_chunk_ids=result.hand_back.cited_chunk_ids,
            tool_results=result.hand_back.tool_results,
        )
        for result in scorecard.results
        if LABEL_TAG in result.case.tags
        and result.hand_back is not None
        and result.case.id not in known
    ]
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [label.model_dump_json() for label in [*labels, *added]]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(added)


def measure_agreement(judge: Judge, labels: list[LabelledNote]) -> Agreement:
    """Judge every labelled note again and compare with the human label."""
    labelled = [label for label in labels if label.human_grounded is not None]
    agreed = errors = 0
    disagreements = []
    for label in labelled:
        verdict = judge(label.to_note(), label.case_id).verdict
        if verdict is None:
            errors += 1
        elif verdict.grounded == label.human_grounded:
            agreed += 1
        else:
            disagreements.append(label.case_id)
    return Agreement(
        labelled=len(labelled), agreed=agreed, judge_errors=errors, disagreements=disagreements
    )
