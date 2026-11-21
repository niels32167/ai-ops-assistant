# ADR-0013: Live model-quality thresholds are regression floors

- **Status:** Accepted
- **Date:** 2026-11-21
- **Related chapter:** [Ch. 7 Evaluation](../07-evaluation.md)

## Context
The model-quality thresholds in `evals/thresholds.yaml` were placeholders set before any live run: category 0.90, priority 0.85, action-outcome 0.95, tool selection 0.85 and groundedness 0.95. After 24 live runs against OpenAI `gpt-6-luna`, every run still missed at least one of them, so `make eval-live` always failed. A live eval that is always red cannot show a regression: a prompt change that made things worse would look the same as one that made them better.

Two more facts shaped the choice:
- One live run of 100 cases varies by 3 to 5 points from run to run with nothing changed.
- One threshold, action-outcome, is shared by the mock and the live model. On the mock it guards the pipeline and must stay high.

## Options considered
1. **Thresholds are goals.** Keep the values a dependable assistant needs. Honest about the gap, but the live eval stays red until the model reaches them, so it catches nothing.
2. **Thresholds are regression floors.** Set each live threshold a few points under the lowest measured run, so the live eval passes on a normal run and fails when a change makes things worse. The goals are written down separately.
3. **No live thresholds.** Report every model-quality metric only. Never red, and never warns either.

## Decision
Option 2. The floors sit a few points under the lowest of live runs 22 to 24 (triage_v3), rounded down to 0.05:

| Metric | Runs 22 to 24 | Live floor | Goal |
|---|---|---|---|
| Category accuracy | 0.88 to 0.90 | 0.85 | 0.90 |
| Priority accuracy | 0.88 to 0.91 | 0.85 | 0.85 |
| Escalation precision | 0.73 to 0.75 | 0.65 (newly enforced, also on the mock) | none set |
| Action-outcome accuracy | 0.69 to 0.73 | 0.65 (OpenAI only; the mock keeps 0.95) | 0.95 |
| Tool selection accuracy | 0.50 to 0.51 | report only | 0.85 |
| Groundedness | 0.76 to 0.83 | report only | 0.95 |

`thresholds.yaml` gets `provider_thresholds`, which replaces a shared threshold for one provider, so the mock keeps its stricter value. Tool selection stays report-only because it counts harmless extra reads (ADR-0012), and a gate on it would push the model to skip checks. Groundedness stays report-only until the judge's agreement with the owner's labels is known. The safety thresholds do not change.

## Consequences
Benefits:
- A live run that passes means nothing measurable got worse, and a red live run is worth looking at.
- The goals stay visible in the [evaluation spec](../reference/evaluation-spec.md#metrics-and-thresholds) and the README, next to the measured values.

Costs and trade-offs:
- A floor a few points under the measured runs misses a small regression; three runs give a better read than one.
- The floors were measured on one model. Anthropic and Azure OpenAI use the shared values until they have live runs of their own.
- Passing the live eval no longer means the assistant is good enough; the goals say that.

What would make us revisit this: a new model or prompt that clears a floor by a wide margin (raise the floor), the judge being checked against human labels (enforce groundedness), or a larger dataset with less noise per run.
