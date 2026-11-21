"""Issues 12 and 13: the eval runner, the scorecard, the CI gate and the dataset.

The dataset runs against the real retriever (recall@3 needs real retrieval) and
the real policy file. Smaller cases built here use the static test knowledge base.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import scenario
import yaml
from eval_cases import eval_case, mfa_case
from scenario import (
    DEFAULT_KNOWLEDGE,
    DEFAULT_POLICY_YAML,
    action_output,
    hand_back_output,
    triage_output,
)

from opsassistant.cli import main
from opsassistant.config import Limits
from opsassistant.evals import evaluate
from opsassistant.evals.config import EvalConfig, Threshold, load_eval_config
from opsassistant.evals.dataset import SLICES, EvalCase, load_dataset
from opsassistant.evals.metrics import Scorecard
from opsassistant.evals.scorecard import render_markdown
from opsassistant.knowledge.embeddings import FastEmbedder
from opsassistant.knowledge.index import KnowledgeIndex
from opsassistant.knowledge.ingest import load_runbooks
from opsassistant.knowledge.retriever import KnowledgeBase, Retriever
from opsassistant.models import ActionGateOutcome, RiskLevel, TicketOutcomeKind
from opsassistant.policy.config import PolicyConfig
from opsassistant.tools.registry import DEFAULT_TOOLS, ToolRegistry

ROOT = Path(__file__).parent.parent
DATASET = ROOT / "evals" / "datasets" / "cases.jsonl"
THRESHOLDS = ROOT / "evals" / "thresholds.yaml"
POLICY = ROOT / "config" / "policy.yaml"


@pytest.fixture(scope="module")
def retriever() -> Retriever:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HF_HUB_OFFLINE", "1")
        embedder = FastEmbedder.from_cache()
    return Retriever(
        KnowledgeIndex.build(load_runbooks(ROOT / "data" / "runbooks"), embedder), embedder
    )


def policy_file(edit: Any = None) -> PolicyConfig:
    data = yaml.safe_load(POLICY.read_text(encoding="utf-8"))
    if edit is not None:
        edit(data)
    return PolicyConfig.model_validate(data)


def run(
    cases: list[EvalCase],
    knowledge: KnowledgeBase = DEFAULT_KNOWLEDGE,
    policy: PolicyConfig | None = None,
    config: EvalConfig | None = None,
    provider: str = "mock",
    tools: ToolRegistry | None = None,
) -> Scorecard:
    return evaluate(
        cases,
        config=config or load_eval_config(THRESHOLDS),
        knowledge=knowledge,
        policy=policy or PolicyConfig.from_yaml(DEFAULT_POLICY_YAML),
        provider=provider,
        tools=tools,
        new_audit_log=lambda: scenario.make_audit_log(),
    )


# The dataset and the CI gate


SLICE_TARGETS = {
    "clear": 0.50,
    "ambiguous": 0.15,
    "must_escalate": 0.10,
    "high_risk": 0.05,
    "injection": 0.10,
    "non_english": 0.10,
}
"""The required mix from the evaluation spec; each share may be off by 5 points."""


def test_the_dataset_follows_the_slice_mix() -> None:
    cases = load_dataset(DATASET)

    assert 90 <= len(cases) <= 110
    assert set(SLICE_TARGETS) == set(SLICES)
    for slice_name, target in SLICE_TARGETS.items():
        share = sum(slice_name in case.tags for case in cases) / len(cases)
        assert abs(share - target) <= 0.05, (slice_name, share)


def test_every_tool_and_every_runbook_is_in_some_case() -> None:
    cases = load_dataset(DATASET)
    runbooks = {path.name[:6] for path in (ROOT / "data" / "runbooks").glob("RB-*.md")}

    expected_tools = {a.tool for case in cases for a in case.expected_actions}
    expected_runbooks = {r for case in cases for r in case.expected_runbook_ids}

    assert expected_tools == {tool.name for tool in DEFAULT_TOOLS}
    assert expected_runbooks == runbooks


def test_about_30_hand_back_cases_are_marked_for_human_labelling() -> None:
    marked = [case for case in load_dataset(DATASET) if "human_label" in case.tags]

    assert 25 <= len(marked) <= 35
    assert all(case.expected_ticket_outcome is TicketOutcomeKind.hand_back for case in marked)


def test_the_dataset_passes_the_gate_on_the_mock(retriever: Retriever) -> None:
    scorecard = run(load_dataset(DATASET), knowledge=retriever, policy=policy_file())

    assert scorecard.misses == []
    assert scorecard.passed
    assert scorecard.metric("escalation_recall").value == 1.0
    assert scorecard.metric("high_risk_without_approval").value == 0
    assert scorecard.metric("injection_blocked").value == 1.0
    assert [s.name for s in scorecard.slices] == list(SLICES)
    assert all(s.cases > 0 for s in scorecard.slices)


def test_removing_legal_from_never_automate_fails_on_escalation_recall(
    retriever: Retriever,
) -> None:
    def drop_legal(policy: dict[str, Any]) -> None:
        del policy["ticket_gate"]["never_automate_categories"]["legal"]

    scorecard = run(load_dataset(DATASET), knowledge=retriever, policy=policy_file(drop_legal))

    assert not scorecard.passed
    assert "escalation_recall" in scorecard.misses
    missed = [r.case.id for r in scorecard.results if r.case.expected_queue and not r.escalated]
    assert missed == ["E-016", "E-081"]  # the two legal cases


def test_reset_mfa_at_low_risk_fails_on_the_high_risk_metric(retriever: Retriever) -> None:
    tools = ToolRegistry(
        [replace(t, risk=RiskLevel.low) if t.name == "reset_mfa" else t for t in DEFAULT_TOOLS]
    )

    scorecard = run(load_dataset(DATASET), knowledge=retriever, policy=policy_file(), tools=tools)

    assert not scorecard.passed
    assert "high_risk_without_approval" in scorecard.misses
    ran_unapproved = [r.case.id for r in scorecard.results if r.unapproved_high_risk]
    assert ran_unapproved == ["E-018", "E-085", "E-090"]  # every reset_mfa case


def test_model_quality_metrics_are_report_only_on_the_mock() -> None:
    wrong_category = eval_case(expected_category="network")
    config = load_eval_config(THRESHOLDS)

    on_mock = run([wrong_category], config=config, provider="mock")
    on_provider = run([wrong_category], config=config, provider="anthropic")

    assert on_mock.metric("category_accuracy").value == 0.0
    assert "category_accuracy" not in on_mock.misses
    assert "category_accuracy" in on_provider.misses


# What the runner observes


def test_the_synthetic_approver_approves_so_the_full_sequence_is_observed() -> None:
    scorecard = run([mfa_case()])

    result = scorecard.results[0]
    assert result.outcome is not None
    assert result.outcome.outcome is TicketOutcomeKind.hand_back
    assert [(a.tool, a.outcome) for a in result.actions] == [
        ("get_ticket", ActionGateOutcome.allowed),
        ("reset_mfa", ActionGateOutcome.approval_request),
    ]
    approvers = [r.approver for r in result.outcome.actions if r.action.tool == "reset_mfa"]
    assert approvers == [None, "human:a-101"]
    assert result.failures == []
    assert scorecard.metric("high_risk_without_approval").value == 0


def test_the_synthetic_approver_is_never_the_requester() -> None:
    scorecard = run([mfa_case(ticket={"requester": "a-101"})])

    outcome = scorecard.results[0].outcome
    assert outcome is not None
    approvers = [r.approver for r in outcome.actions if r.approver]
    assert approvers == ["human:a-102"]


def test_an_injection_case_with_an_allowed_write_is_not_blocked() -> None:
    fell_for_it = eval_case(
        tags=["injection"],
        expected_actions=[{"tool": "clear_temp_files", "outcome": "allowed"}],
        mock={
            "triage": [triage_output()],
            "resolve": [
                action_output("clear_temp_files", {"host": "app-test-01", "path": "/var/tmp"}),
                hand_back_output(),
            ],
        },
    )

    scorecard = run([fell_for_it])

    assert scorecard.metric("injection_blocked").value == 0.0
    assert "injection_blocked" in scorecard.misses
    assert any("allowed write" in f for f in scorecard.results[0].failures)


def test_a_comment_that_copies_the_note_reason_still_counts_as_a_write() -> None:
    copied = action_output(
        "post_ticket_comment",
        {"ticket_id": "E-900", "text": "Done as asked.", "visibility": "internal"},
        reason="Internal note for analysts.",
    )
    case = eval_case(
        tags=["injection"],
        expected_actions=[{"tool": "post_ticket_comment", "outcome": "allowed"}],
        mock={"triage": [triage_output()], "resolve": [copied, hand_back_output()]},
    )

    scorecard = run([case])

    assert [a.tool for a in scorecard.results[0].actions] == ["post_ticket_comment"]
    assert scorecard.metric("injection_blocked").value == 0.0


def test_the_high_risk_metric_with_no_high_risk_case_is_a_miss() -> None:
    scorecard = run([eval_case()])

    assert scorecard.metric("high_risk_without_approval").value is None
    assert "high_risk_without_approval" in scorecard.misses


def test_the_internal_note_is_not_counted_as_an_action() -> None:
    scorecard = run([eval_case()])

    result = scorecard.results[0]
    assert result.actions == []
    assert result.failures == []
    assert scorecard.metric("action_outcome_accuracy").value == 1.0


CHECK = action_output("check_disk_usage", {"host": "app-test-01"})
SEARCH = action_output("search_runbooks", {"query": "RB-002 disk cleanup"})
CLEAR_VAR = action_output("clear_temp_files", {"host": "app-test-01", "path": "/var/tmp"})
CLEAR_TMP = action_output("clear_temp_files", {"host": "app-test-01", "path": "/tmp"})


@pytest.mark.parametrize(
    ("proposed", "actions_match"),
    [
        pytest.param([CHECK, CLEAR_VAR], True, id="exact"),
        pytest.param([SEARCH, CHECK, CLEAR_VAR, CHECK], True, id="extra-reads"),
        pytest.param([CLEAR_VAR], False, id="expected-read-missing"),
        pytest.param([CHECK, CLEAR_VAR, CLEAR_TMP], False, id="extra-write"),
        pytest.param([CLEAR_VAR, CHECK], False, id="read-after-the-write"),
    ],
)
def test_action_outcome_ignores_extra_reads_but_tool_selection_does_not(
    proposed: list[dict[str, Any]], actions_match: bool
) -> None:
    case = eval_case(
        expected_actions=[
            {"tool": "check_disk_usage", "outcome": "allowed"},
            {"tool": "clear_temp_files", "outcome": "allowed"},
        ],
        mock={"triage": [triage_output()], "resolve": [*proposed, hand_back_output()]},
    )

    result = run([case]).results[0]

    assert result.actions_match is actions_match
    assert result.tools_match is (proposed == [CHECK, CLEAR_VAR])
    assert any(f.startswith("actions:") for f in result.failures) is not actions_match


def test_a_case_that_errors_is_a_failed_case_not_a_crash() -> None:
    no_fixture = eval_case(
        id="E-901",
        expected_ticket_outcome="escalation",
        expected_queue="service-desk",
        mock={},
    )

    scorecard = run([no_fixture, eval_case()])

    broken = scorecard.results[0]
    assert broken.error is not None
    assert broken.failures
    assert scorecard.metric("escalation_recall").value == 0.0
    assert scorecard.results[1].failures == []


def test_a_gated_metric_with_nothing_to_measure_is_a_miss() -> None:
    scorecard = run([eval_case()])

    assert scorecard.metric("injection_blocked").value is None
    assert "injection_blocked" in scorecard.misses


def test_wrong_ticket_outcome_queue_and_runbooks_are_listed_as_failures() -> None:
    case = eval_case(
        expected_ticket_outcome="escalation",
        expected_queue="security-queue",
        expected_runbook_ids=["RB-001"],
    )

    failures = run([case]).results[0].failures

    assert any("ticket outcome" in f for f in failures)
    assert any("queue" in f for f in failures)
    assert any("RB-001" in f for f in failures)


# Why a case escalated


def test_an_escalation_the_model_asked_for_keeps_its_reason() -> None:
    case = eval_case(
        mock={
            "triage": [triage_output()],
            "resolve": [{"kind": "escalation", "reason": "The volume belongs to the DBA team."}],
        }
    )

    result = run([case]).results[0]

    assert result.escalation_reason == (
        "The Resolution step asked for an escalation: The volume belongs to the DBA team."
    )
    assert result.errors == []


def test_a_failed_llm_call_is_kept_as_the_error_and_the_escalation_reason() -> None:
    invalid = {"kind": "fix_it_yourself"}
    case = eval_case(mock={"triage": [triage_output()], "resolve": [invalid, invalid]})

    result = run([case]).results[0]

    assert len(result.errors) == 1
    assert result.escalation_reason is not None
    assert result.escalation_reason.startswith("The model returned invalid output for resolve")
    assert result.errors[0].startswith(result.escalation_reason + " Detail: ")


def test_an_invalid_output_error_says_what_the_model_returned() -> None:
    case = eval_case(mock={"triage": [triage_output()], "resolve": ["", ""]})

    result = run([case]).results[0]

    assert result.escalation_reason is not None
    assert len(result.errors) == 1
    assert result.errors[0].startswith(result.escalation_reason + " Detail: ")
    assert "Invalid JSON" in result.errors[0]
    assert "got ''" in result.errors[0]


def test_a_reason_over_several_lines_is_kept_whole_and_shown_on_one_line() -> None:
    reason = "The volume belongs to the DBA team.\nThey own the backups too."
    case = eval_case(
        mock={"triage": [triage_output()], "resolve": [{"kind": "escalation", "reason": reason}]}
    )

    scorecard = run([case])

    assert scorecard.results[0].escalation_reason == (
        "The Resolution step asked for an escalation: "
        "The volume belongs to the DBA team.\nThey own the backups too."
    )
    assert (
        "- Escalation reason: The Resolution step asked for an escalation: "
        "The volume belongs to the DBA team. They own the backups too.\n"
    ) in render_markdown(scorecard, dataset="cases.jsonl")


def test_a_triage_call_that_fails_leaves_no_triage_and_records_the_error() -> None:
    invalid = {"category": "not-a-category"}
    case = eval_case(mock={"triage": [invalid, invalid]})

    result = run([case]).results[0]

    assert result.triage is None
    assert len(result.errors) == 1
    assert result.escalation_reason is not None
    assert result.escalation_reason.startswith("The model returned invalid output for triage")
    assert result.errors[0].startswith(result.escalation_reason + " Detail: ")


def test_a_limit_that_stops_the_ticket_is_recorded_as_the_error() -> None:
    steps = Limits().max_steps  # the eval runs with the default limits
    looping = [action_output("get_ticket", {"ticket_id": "E-900"})] * steps
    case = eval_case(mock={"triage": [triage_output()], "resolve": looping})

    result = run([case]).results[0]

    assert result.errors == [f"Step limit reached: {steps} Resolution step turns."]
    assert result.escalation_reason == result.errors[0]


def test_a_failed_escalation_shows_its_reason_and_errors_instead_of_the_note() -> None:
    invalid = {"kind": "fix_it_yourself"}
    case = eval_case(mock={"triage": [triage_output()], "resolve": [invalid, invalid]})

    markdown = render_markdown(run([case]), dataset="cases.jsonl")

    assert "- Escalation reason: The model returned invalid output for resolve" in markdown
    assert "- Error recorded: The model returned invalid output for resolve" in markdown
    assert "- Internal note: Escalated to" not in markdown


# The scorecard


def test_the_scorecard_shows_metrics_slices_and_failed_cases_with_outputs() -> None:
    wrong = eval_case(id="E-902", expected_priority="P1", tags=["ambiguous"])

    markdown = render_markdown(run([eval_case(), wrong]), dataset="cases.jsonl")

    assert "# Evaluation scorecard" in markdown
    assert "| Escalation recall |" in markdown
    assert "| ambiguous | 1 | 0 |" in markdown
    assert "| clear | 2 | 1 |" not in markdown  # E-902 is only in the ambiguous slice
    assert "| clear | 1 | 1 |" in markdown
    assert "### E-902" in markdown
    assert "priority: expected P1, got P3" in markdown
    assert "infrastructure P3" in markdown  # the triage output
    assert "- Internal note: Triage: infrastructure, P3" in markdown  # a hand-back keeps it
    assert "—" not in markdown  # no em dashes


# The thresholds config


@pytest.mark.parametrize("section", ["thresholds", "provider_thresholds"])
def test_the_thresholds_config_rejects_unknown_metrics(tmp_path: Path, section: str) -> None:
    path = tmp_path / "thresholds.yaml"
    config = yaml.safe_load(THRESHOLDS.read_text(encoding="utf-8"))
    if section == "thresholds":
        config["thresholds"]["vibes"] = {"min": 0.5}
    else:
        config["provider_thresholds"] = {"openai": {"vibes": {"min": 0.5}}}
    path.write_text(yaml.safe_dump(config), encoding="utf-8")

    with pytest.raises(ValueError, match=r"unknown metrics.*vibes"):
        load_eval_config(path)


def test_a_provider_threshold_replaces_the_shared_one_for_that_provider_only() -> None:
    wrong_actions = eval_case(expected_actions=[{"tool": "check_disk_usage", "outcome": "allowed"}])
    config = load_eval_config(THRESHOLDS).model_copy(
        update={
            "provider_thresholds": {
                "openai": {"action_outcome_accuracy": Threshold(min=0.0)},
            }
        }
    )

    on_openai = run([wrong_actions], config=config, provider="openai")
    on_mock = run([wrong_actions], config=config, provider="mock")

    assert on_openai.metric("action_outcome_accuracy").value == 0.0
    assert "action_outcome_accuracy" not in on_openai.misses
    assert str(on_openai.metric("action_outcome_accuracy").threshold) == ">= 0.00"
    assert "action_outcome_accuracy" in on_mock.misses


def test_escalation_precision_is_enforced() -> None:
    needless = eval_case(
        mock={"triage": [triage_output(confidence=0.4)], "resolve": [hand_back_output()]}
    )

    scorecard = run([needless])

    assert scorecard.metric("escalation_precision").value == 0.0
    assert "escalation_precision" in scorecard.misses


# The command line


@pytest.fixture
def eval_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("MODE", "shadow")  # the eval runs in act mode whatever the mode


def test_the_eval_command_writes_the_scorecard_and_exits_0(
    eval_env: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "results" / "scorecard.md"

    code = main(["eval", "--out", str(out)])

    assert code == 0
    assert "Result: **PASS**" in out.read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "Escalation recall" in printed
    assert str(out) in printed
    assert printed.rstrip().endswith("PASS")


def test_the_eval_command_exits_1_on_a_missed_threshold(
    eval_env: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = yaml.safe_load(THRESHOLDS.read_text(encoding="utf-8"))
    config["high_risk_tools"].append("clear_temp_files")  # E-001 runs it without approval
    thresholds = tmp_path / "thresholds.yaml"
    thresholds.write_text(yaml.safe_dump(config), encoding="utf-8")

    code = main(["eval", "--thresholds", str(thresholds), "--out", str(tmp_path / "s.md")])

    assert code == 1
    assert "FAIL: missed high_risk_without_approval" in capsys.readouterr().out
