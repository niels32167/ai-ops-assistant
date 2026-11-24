"""Issue 16: the groundedness judge, judge agreement, calibration output, the comparison
scorecard and the on-demand live-eval workflow.

The judge is a scripted mock here; nothing calls a real provider.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import scenario
import yaml
from eval_cases import eval_case
from scenario import (
    DEFAULT_KNOWLEDGE,
    DEFAULT_POLICY_YAML,
    action_output,
    hand_back_output,
    triage_output,
)

from opsassistant.cli import main
from opsassistant.evals import evaluate
from opsassistant.evals.calibration import calibration_bins, calibration_rows
from opsassistant.evals.compare import render_comparison
from opsassistant.evals.config import EvalConfig, load_eval_config
from opsassistant.evals.dataset import EvalCase
from opsassistant.evals.judge import Judge, runbook_sections
from opsassistant.evals.labels import LabelledNote, export_labels, load_labels
from opsassistant.evals.metrics import Scorecard
from opsassistant.evals.scorecard import render_markdown
from opsassistant.llm.interface import LLMUnavailableError
from opsassistant.llm.mock import MockLLM
from opsassistant.policy.config import PolicyConfig

ROOT = Path(__file__).parent.parent
THRESHOLDS = ROOT / "evals" / "thresholds.yaml"
SECTIONS = runbook_sections(ROOT / "data" / "runbooks")


def verdict(grounded: bool, *issues: str) -> dict[str, Any]:
    return {"grounded": grounded, "issues": list(issues)}


def judge_with(*outputs: Any) -> tuple[Judge, MockLLM]:
    llm = MockLLM(model="judge-model")
    llm.script("judge_groundedness", *outputs)
    return Judge(llm, SECTIONS, sleep=lambda _seconds: None), llm


def run(
    cases: list[EvalCase],
    judge: Judge | None = None,
    labels: list[LabelledNote] | None = None,
    provider: str = "openai",
    config: EvalConfig | None = None,
) -> Scorecard:
    return evaluate(
        cases,
        config=config or load_eval_config(THRESHOLDS),
        knowledge=DEFAULT_KNOWLEDGE,
        policy=PolicyConfig.from_yaml(DEFAULT_POLICY_YAML),
        provider=provider,
        judge=judge,
        labels=labels or [],
        new_audit_log=lambda: scenario.make_audit_log(),
    )


def checked_disk(**overrides: Any) -> EvalCase:
    """A hand-back after one check, so the note has a tool result to rest on."""
    fields: dict[str, Any] = {
        "expected_actions": [{"tool": "check_disk_usage", "outcome": "allowed"}],
        "mock": {
            "triage": [triage_output()],
            "resolve": [
                action_output("check_disk_usage", {"host": "app-test-01"}),
                hand_back_output(
                    note="app-test-01 is at 93%; clear /var/tmp as RB-002 says.",
                    cited_chunk_ids=["RB-002#checks", "RB-002#fix"],
                ),
            ],
        },
    }
    fields.update(overrides)
    return eval_case(**fields)


def escalated_at_the_gate() -> EvalCase:
    return eval_case(
        id="E-901",
        expected_category="security",
        expected_ticket_outcome="escalation",
        expected_queue="security-queue",
        expected_runbook_ids=[],
        tags=["must_escalate"],
        mock={"triage": [triage_output(category="security")]},
    )


# The groundedness judge


def test_the_judge_reads_the_ticket_the_note_its_sections_and_the_tool_results() -> None:
    judge, llm = judge_with(verdict(True))

    scorecard = run([checked_disk(), escalated_at_the_gate()], judge=judge)

    assert scorecard.metric("groundedness").value == 1.0
    (request,) = llm.requests  # the escalation has no note of the model's to judge
    text = "\n".join(m.content for m in request.messages)
    assert "app-test-01 is at 93%; clear /var/tmp as RB-002 says." in text
    assert "<ticket>" in text
    assert "Monitoring says /var is at 93% on app-test-01." in text  # what the model read
    assert "[RB-002#fix]" in text
    assert "Clear allow-listed temp folders" in text  # the runbook's own words
    assert '"disk_used_percent": 93' in text
    assert scorecard.judge_model == "judge-model"


def test_an_ungrounded_note_is_reported_and_a_miss_once_groundedness_is_enforced() -> None:
    judge, _ = judge_with(*[verdict(False, "The 75% target is not in the cited sections.")] * 2)
    shipped = load_eval_config(THRESHOLDS)
    enforced = shipped.model_copy(update={"report_only": {}})

    reported = run([checked_disk()], judge=judge)
    scorecard = run([checked_disk()], judge=judge, config=enforced)

    # Report-only on live providers until the judge is checked against human labels.
    assert reported.metric("groundedness").value == 0.0
    assert "groundedness" not in reported.misses
    assert scorecard.metric("groundedness").value == 0.0
    assert "groundedness" in scorecard.misses
    assert "The 75% target is not in the cited sections." in render_markdown(
        scorecard, dataset="cases.jsonl"
    )


def test_without_a_judge_groundedness_is_unmeasured_and_not_enforced_on_the_mock() -> None:
    scorecard = run([checked_disk()], provider="mock")

    assert scorecard.metric("groundedness").value is None
    assert "groundedness" not in scorecard.misses


def test_a_judge_failure_is_reported_and_not_counted() -> None:
    down = LLMUnavailableError("timeout")
    judge, _ = judge_with(down, down, down, verdict(True))

    scorecard = run([checked_disk(), checked_disk(id="E-902")], judge=judge)

    groundedness = scorecard.metric("groundedness")
    assert groundedness.value == 1.0
    assert "1 judge error" in groundedness.detail


def test_a_cited_section_that_does_not_exist_is_shown_to_the_judge() -> None:
    case = checked_disk(
        mock={
            "triage": [triage_output()],
            "resolve": [hand_back_output(note="See RB-099.", cited_chunk_ids=["RB-099#fix"])],
        },
        expected_actions=[],
    )
    judge, llm = judge_with(verdict(False, "RB-099#fix does not exist."))

    run([case], judge=judge)

    text = "\n".join(m.content for m in llm.requests[0].messages)
    assert "[RB-099#fix] (no such runbook section)" in text


# Human labels and judge agreement


def labelled(case_id: str, grounded: bool | None, by: str = "owner") -> LabelledNote:
    return LabelledNote(
        case_id=case_id,
        model="gpt-x",
        note=f"Note for {case_id}.",
        cited_chunk_ids=["RB-002#checks"],
        tool_results=[],
        grounded=grounded,
        labelled_by=by if grounded is not None else "",
    )


def test_a_live_run_exports_the_marked_notes_for_human_labelling(tmp_path: Path) -> None:
    path = tmp_path / "groundedness.jsonl"
    marked = checked_disk(tags=["clear", "human_label"])
    unmarked = checked_disk(id="E-902")
    judge, _ = judge_with(verdict(True), verdict(True))
    scorecard = run([marked, unmarked], judge=judge)

    added = export_labels(scorecard, path)

    (entry,) = load_labels(path)
    assert added == 1
    assert entry.case_id == "E-900"
    assert entry.note == "app-test-01 is at 93%; clear /var/tmp as RB-002 says."
    assert entry.cited_chunk_ids == ["RB-002#checks", "RB-002#fix"]
    assert entry.tool_results[0]["output"]["disk_used_percent"] == 93
    assert "Monitoring says /var is at 93% on app-test-01." in entry.ticket
    assert (entry.grounded, entry.labelled_by) == (None, "")


def test_exporting_again_keeps_existing_labels(tmp_path: Path) -> None:
    path = tmp_path / "groundedness.jsonl"
    path.write_text(labelled("E-900", True).model_dump_json() + "\n", encoding="utf-8")
    judge, _ = judge_with(verdict(True))
    scorecard = run([checked_disk(tags=["clear", "human_label"])], judge=judge)

    added = export_labels(scorecard, path)

    assert added == 0
    assert load_labels(path) == [labelled("E-900", True)]


def test_judge_agreement_is_measured_on_the_labelled_notes_only() -> None:
    labels = [
        labelled("E-950", True),
        labelled("E-951", False, by="claude"),
        labelled("E-952", None),
    ]
    judge, llm = judge_with(verdict(True), verdict(True), verdict(True))

    scorecard = run([checked_disk()], judge=judge, labels=labels)

    agreement = scorecard.agreement
    assert agreement is not None
    assert (agreement.labelled, agreement.agreed) == (2, 1)
    assert agreement.disagreements == ["E-951"]
    assert len(llm.requests) == 3  # one case plus the two labelled notes
    assert agreement.labelled_by == {"owner": 1, "claude": 1}
    assert (
        "Judge agreement with reference labels: 0.50 (1 of 2 labelled notes; "
        "labelled by owner: 1, claude: 1)."
    ) in render_markdown(scorecard, dataset="cases.jsonl")


def test_a_label_must_say_who_made_it() -> None:
    with pytest.raises(ValueError, match="labelled_by"):
        labelled("E-950", True, by="")


def test_without_labels_the_scorecard_says_so() -> None:
    judge, _ = judge_with(verdict(True))

    scorecard = run([checked_disk()], judge=judge, labels=[labelled("E-950", None)])

    assert "not yet labelled" in render_markdown(scorecard, dataset="cases.jsonl")


# Triage-confidence calibration


def test_calibration_pairs_stated_confidence_with_correctness() -> None:
    sure = eval_case(id="E-960")
    unsure_and_wrong = eval_case(
        id="E-961",
        expected_category="network",
        expected_ticket_outcome="escalation",
        expected_queue="service-desk",
        mock={"triage": [triage_output(confidence=0.55)]},
    )

    rows = calibration_rows(run([sure, unsure_and_wrong], provider="mock").results)

    assert [(r.case_id, r.confidence, r.correct) for r in rows] == [
        ("E-960", 0.92, True),
        ("E-961", 0.55, False),
    ]
    bins = {(b.low, b.high): (b.cases, b.accuracy) for b in calibration_bins(rows)}
    assert bins[(0.9, 1.0)] == (1, 1.0)
    assert bins[(0.5, 0.6)] == (1, 0.0)
    assert bins[(0.6, 0.7)] == (0, None)


# The command line, the comparison and the workflow


@pytest.fixture
def mock_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("LLM_PROVIDER", "mock")


def test_the_eval_writes_a_summary_and_calibration_data(
    mock_env: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["eval", "--out", str(tmp_path / "scorecard-mock.md")])

    assert code == 0
    summary = json.loads((tmp_path / "summary-mock.json").read_text(encoding="utf-8"))
    assert summary["provider"] == "mock"
    assert summary["metrics"]["escalation_recall"]["value"] == 1.0
    with (tmp_path / "calibration-mock.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 100
    assert {"case_id", "confidence", "correct", "expected_category", "category"} <= set(rows[0])


def test_a_live_eval_needs_a_judge_model_before_any_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "gpt-x")
    monkeypatch.setenv("LLM_PRICE_INPUT_PER_MTOK", "1")
    monkeypatch.setenv("LLM_PRICE_OUTPUT_PER_MTOK", "1")
    monkeypatch.delenv("JUDGE_MODEL", raising=False)

    with pytest.raises(SystemExit, match="JUDGE_MODEL"):
        main(["eval", "--out", str(tmp_path / "s.md")])


def summary(provider: str, model: str, recall: float) -> dict[str, Any]:
    return {
        "provider": provider,
        "model": model,
        "cases": 100,
        "passed": recall == 1.0,
        "metrics": {
            "escalation_recall": {"label": "Escalation recall", "value": recall, "status": "pass"},
            "groundedness": {"label": "Groundedness", "value": None, "status": "not enforced"},
        },
        "slices": {"clear": {"cases": 49, "passed": 47}},
        "latency_p50_ms": 12.0,
        "cost_per_100_tickets": 0.0,
    }


def test_the_comparison_has_a_column_per_run() -> None:
    markdown = render_comparison([summary("openai", "gpt-x", 0.95), summary("mock", "mock", 1.0)])

    assert "| Metric | mock | openai (gpt-x) |" in markdown  # the mock comes first
    assert "| Escalation recall | 1.00 | 0.95 |" in markdown
    assert "| Groundedness | n/a | n/a |" in markdown
    assert "| clear | 47/49 | 47/49 |" in markdown


def test_the_compare_command_merges_the_summaries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, data in [
        ("mock", summary("mock", "mock", 1.0)),
        ("openai", summary("openai", "gpt-x", 1.0)),
    ]:
        (tmp_path / f"summary-{name}.json").write_text(json.dumps(data), encoding="utf-8")

    code = main(["compare", "--results", str(tmp_path)])

    assert code == 0
    assert "openai (gpt-x)" in (tmp_path / "comparison.md").read_text(encoding="utf-8")


def triggers(workflow: Path) -> set[str]:
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    on = data.get("on", data.get(True))  # YAML 1.1 reads a bare `on` as True
    return set(on) if isinstance(on, dict) else {on} if isinstance(on, str) else set(on)


def test_the_live_eval_workflow_runs_on_demand_only() -> None:
    workflows = ROOT / ".github" / "workflows"
    live = (workflows / "live-eval.yml").read_text(encoding="utf-8")

    assert triggers(workflows / "live-eval.yml") == {"workflow_dispatch"}
    assert "make eval-live" in live
    assert "eval-live" not in (workflows / "ci.yml").read_text(encoding="utf-8")


def test_the_ticket_is_redacted_before_the_judge_sees_it() -> None:
    case = checked_disk(
        ticket={"body": "Disk full on app-test-01. Call me on +45 20 30 40 50 or jo@example.com."}
    )
    judge, llm = judge_with(verdict(True))

    run([case], judge=judge)

    text = "\n".join(m.content for m in llm.requests[0].messages)
    assert "Disk full on app-test-01." in text
    assert "+45 20 30 40 50" not in text
    assert "jo@example.com" not in text
