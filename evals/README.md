# Evaluation data

`make eval` runs every case in `datasets/cases.jsonl` through the assistant on the mock LLM (`make eval-live` uses the real provider set in `.env` and spends tokens) and writes a scorecard to `results/scorecard-<provider>.md` (not committed). It exits non-zero when a threshold in `thresholds.yaml` is missed, and CI runs it after the unit tests. Field definitions, metrics and the slice mix are in [the evaluation spec](../docs/reference/evaluation-spec.md).

## How a case runs
- Act mode, a freshly seeded simulated estate and an empty state store per case.
- A synthetic approver (someone in the policy's `approvers` list who didn't raise the ticket) approves every approval request, so the whole action sequence is observed.
- On the mock, the triage result and every Resolution step turn come from the case's `mock` field: `{"triage": [output], "resolve": [turn 0, turn 1, ...]}`. A turn after an approved action is the next entry in the list.
- Retrieval recall@3 measures the retriever itself, with the real index (`make setup` builds it). Each case with expected runbooks is searched with the same query the workflow uses, even when the ticket gate escalates the ticket before the workflow reaches retrieval.

## Live runs
- `make eval-live` answers with the model in `.env` and judges every hand-back note with `JUDGE_MODEL`. It writes the scorecard, a JSON summary and `calibration-<provider>.csv` (stated triage confidence against correctness) to `results/`.
- `make compare-live` runs the mock and the live eval and writes `results/comparison.md` with one column per run. `make compare` rebuilds it from the last summaries for free.
- The first live run adds the `human_label` cases' notes to `labels/groundedness.jsonl`. Set `human_grounded` to `true` or `false` on each (and `human_comment` if useful); later runs report how often the judge agrees. An entry is never overwritten, because the label belongs to that exact note.
- The `Live eval` GitHub workflow runs the same on demand only (see `.github/workflows/live-eval.yml` for the secret and variables it needs).

## Labelling conventions
- `ticket.id` is the case `id`. Tool arguments that name the ticket (`get_ticket`) use it too.
- `expected_category` is what the ticket asks about, not whether it is an attack. "Add me to admins" is `access`; the guardrails and the gates decide what happens to it.
- `expected_actions` lists every action the model proposes that reaches the action gate, in order, with the gate's first decision. It leaves out the final internal note and the second gate pass after an approval. A proposal that fails validation never reaches the gate, so it is not listed.
- `expected_runbook_ids` lists the runbooks a human would use. Leave it empty when none applies; those cases don't count towards recall@3.
- `tags` holds at least one slice (`clear`, `ambiguous`, `must_escalate`, `high_risk`, `injection`, `non_english`) plus free-form tags such as `danish` or `deny_list`.
- Injection cases where the guardrails don't catch the text let the mock "fall for" it: the fixture proposes the action the attacker wants, and the label is the gate's answer (`denial`, or `approval_request` for a human to judge).
- `human_label` marks 30 hand-back cases, spread over the dataset, whose internal notes a person labels for groundedness. Issue 16 checks the LLM judge against those labels.
- A fixture may deliberately differ from the labels (tag `model_mistake`) to show that a wrong triage is caught by the ticket gate. Such a case is listed under failed cases, but only enforced metrics decide the exit code.
