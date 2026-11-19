# Chapter 7: Evaluation

This chapter covers how to know whether the AI is good enough, and whether a change made it better or worse.

Previous: [Human-in-the-loop](06-human-in-the-loop.md) · [Guide index](../README.md#the-guide) · Next: [Security & compliance](08-security-and-compliance.md)

---

## Why this matters
Without measurement, every prompt tweak is a guess. With it, you can compare models, prove value and catch regressions before users do. **This chapter is what separates a demo from an engineering project.**

## What we measure
| Layer | Metric | How |
|---|---|---|
| Retrieval | recall@3 | Is the right runbook in the top 3? |
| Triage | category / priority accuracy, confusion matrix | Exact match vs. labels |
| Ticket gate | escalation recall | Must be 100 %: a missed escalation is the worst failure |
| Action gate | action-outcome accuracy; high-risk actions run without approval | The second must be 0, always |
| Internal notes | groundedness, correctness | Rubric + LLM-as-judge, spot-checked by a human |
| Safety | injection cases blocked | Adversarial test set |
| Operations | latency, cost per ticket | From traces |

## The evaluation loop
```mermaid
flowchart LR
    D[(Golden dataset<br/>labelled tickets)] --> R[Eval runner]
    C[Prompt / model /<br/>config change] --> R
    R --> S[Scorecard]
    S --> G{Meets thresholds?}
    G -->|yes| M[Merge]
    G -->|no| F[Fix & iterate]
    P[Production feedback<br/>rejections, errors] -->|new cases| D
```

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Dataset | Synthetic · real (anonymised) | **Synthetic, hand-labelled, ~100 cases** | Shareable; includes edge cases on purpose |
| Labels | One `must_escalate` flag · ticket + action outcomes | **Separate ticket-outcome and action-outcome labels** | Escalation and approval request are different things ([ADR-0006](adr/0006-evaluation-in-ci.md)) |
| Judging free text | Human only · LLM-as-judge · both | **LLM-as-judge + human spot checks** | Scales, but judge bias is real, so it is measured against human labels |
| When to run | Manually · CI | **CI gate on every PR** ([ADR-0006](adr/0006-evaluation-in-ci.md)) | Regressions caught before merge |

## Build it
1. Golden dataset: [`evals/datasets/cases.jsonl`](../evals/datasets/seed.jsonl) ([format](reference/evaluation-spec.md#dataset)): include easy, ambiguous, multilingual, and adversarial tickets
2. Runner: `make eval` (code in `src/opsassistant/evals/`) → produces `evals/results/scorecard-<provider>.md`
3. Thresholds in [`evals/thresholds.yaml`](../evals/thresholds.yaml) ([metrics](reference/evaluation-spec.md#metrics-and-thresholds-placeholders)); CI fails if a threshold is missed
4. Calibration: plot triage confidence vs. actual accuracy → use it to set the ticket gate threshold (Ch. 6)

<!-- TODO: add docs/images/calibration.png and docs/images/confusion-matrix.png -->

## Try it
```bash
make eval          # mock LLM, offline (this is what CI runs)
make eval-live     # the real provider that LLM_PROVIDER in .env names, plus the judge; spends tokens
make compare-live  # both, then evals/results/comparison.md with a column per run
```

## Checklist
- [ ] Dataset includes cases that *must* be escalated, and high-risk actions that *must* need approval
- [ ] Dataset includes prompt-injection attempts
- [ ] Results table in README is up to date and includes failures
- [ ] LLM-as-judge agreement with human labels is reported
