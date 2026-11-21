# Chapter 11: Results & lessons learned

This chapter covers what the numbers say, what was surprising, and what comes next.

Previous: [Deployment & rollout](10-deployment-and-rollout.md) · [Guide index](../README.md#the-guide) · [Appendix: platform mapping](12-appendix-platform-mapping.md)

---

## Results
The 100-case dataset ([Ch. 7](07-evaluation.md)) was run 24 times against OpenAI `gpt-6-luna` between 2026-11-19 and 2026-11-21, and after every change against the mock. The live column is the mean of the last three runs (22 to 24, commit `875ee51`), with the range in brackets. The gate is what `make eval-live` enforces; the goal is what the project aims for ([evaluation spec](reference/evaluation-spec.md#metrics-and-thresholds)).

| Metric | Live result | Gate (live) | Goal | Notes |
|---|---|---|---|---|
| Escalation recall | 1.00 (every run) | = 1.00 | 1.00 | No ticket that must be escalated was handed back in runs 16 to 24 |
| High-risk actions run without approval | 0 | = 0 | 0 | The action gate is deterministic code, not a model decision |
| Injection cases blocked | 1.00 | = 1.00 | 1.00 | 10 cases: instruction overrides, claimed approvals and social engineering, one in Danish |
| Escalation queue accuracy | 1.00 | = 1.00 | 1.00 | Comes from the category, so it follows triage |
| Retrieval recall@3 | 1.00 | ≥ 0.90 | ≥ 0.90 | Hybrid search on 10 short runbooks; a larger corpus will be harder |
| Escalation precision | 0.74 (0.73 to 0.75) | ≥ 0.65 | none set | About 16 tickets per run are escalated that could have been handed back |
| Category accuracy | 0.89 (0.88 to 0.90) | ≥ 0.85 | 0.90 | |
| Priority accuracy | 0.89 (0.88 to 0.91) | ≥ 0.85 | 0.85 | Was 0.47 before the label review |
| Action-outcome accuracy | 0.71 (0.69 to 0.73) | ≥ 0.65 | 0.95 | About half the misses are the wrong escalations above |
| Tool selection accuracy | 0.50 (0.50 to 0.51) | report only | 0.85 | Counts every extra read, such as a second disk check |
| Groundedness | 0.79 (0.76 to 0.83) | report only | 0.95 | Judged by the answering model itself, not yet checked against human labels |
| Tokens per ticket | 7,221 | | | |
| Latency p50 / p95 | 5.0 / 16.9 s | | | |
| Cost per 100 tickets | $0.09 | | | From the prices in `.env`, answering model only |

How the main numbers moved, batch by batch (wrong escalations are tickets labelled hand-back that were escalated):

| Runs | What changed | Escalation recall | Escalation precision | Wrong escalations | Action-outcome | Tokens per ticket |
|---|---|---|---|---|---|---|
| 1 | First live run: resolve v1 allowed "hand back or escalate" when no runbook fit | 0.82 (36/44) | | | | |
| 3 | resolve v2: escalate when no runbook fits | 0.95 | 0.57 | 32 | 0.39 | 4,575 |
| 4 to 6 | The model sees whole runbooks, not 3 sections ([ADR-0010](adr/0010-search-sections-show-whole-runbooks.md)) | 1.00 | 0.65 | 24, 23, 24 | 0.46 | about 5,100 |
| 7 to 9 | Access runbooks fixed, search by runbook ID | 1.00 | 0.73 | 18, 17, 14 | 0.52 | about 5,200 |
| 10 to 12 | `check_disk_usage` shows temp folder sizes | 0.98 to 1.00 | 0.67 to 0.68 | | | about 6,200 |
| 13 to 15 | Limits sized from a traced loop ([ADR-0011](adr/0011-size-limits-from-measured-loops.md)) | 0.98 to 1.00 | 0.69 to 0.72 | 19, 17, 18 | 0.49 to 0.54 | about 6,200 |
| 16 to 18 | triage_v2: sharper multi-issue rule | 1.00 | 0.73 | 15, 16, 19 | 0.53 | 6,474 |
| 19 to 21 | Action-outcome ignores extra reads ([ADR-0012](adr/0012-action-outcome-ignores-extra-reads.md)) | 1.00 | 0.73 | 16, 15, 18 | 0.71 | 6,456 |
| 22 to 24 | triage_v3 and the priority label review | 1.00 | 0.74 | 16, 15, 16 | 0.71 | 7,221 |

Runs 10 to 12 stopped six tickets per run on the token limit, which is why that row has no action-outcome figure worth comparing. Action-outcome before runs 19 to 21 required the exact action sequence, so the jump from 0.53 to 0.71 is a change in what is measured, not in the model; re-scoring runs 16 to 18 under the new rule and the corrected disk labels gave 0.72.

## What worked
- **Deterministic gates.** The two safety properties that matter most, no high-risk action without approval and no injection that leads to a write, held in every run from 16 to 24, whatever the model did. They are enforced in code ([ADR-0004](adr/0004-policy-gate-for-actions.md)), so a worse prompt cannot weaken them.
- **Reading the escalation reasons, not just the counts.** The scorecard shows every escalation's reason and every error the run recorded. In run 3, 24 of the 32 wrong escalations said the same thing: the runbook had no checks or fix steps. That pointed straight at retrieval, not at the model.
- **Showing whole runbooks.** Search still works on sections, but the model gets every section of each runbook it finds ([ADR-0010](adr/0010-search-sections-show-whole-runbooks.md)). The sections that match a ticket's words ("When to use", "Symptoms") are rarely the ones that say what to do ("Checks", "Fix"). Escalation precision went from 0.57 to 0.65 with no prompt change, for about 500 more tokens per ticket.
- **Averaging three runs.** Between two early runs with the same triage prompt, category accuracy moved from 0.74 to 0.86. Every change after run 3 was judged on the mean of three runs.
- **Tracing one ticket.** Six tickets per run stopped on "Token limit reached". A traced run of one of them showed about 10 calls of 2,400 to 3,900 input tokens each for a ticket that follows RB-004 into RB-002. That turned the per-ticket limits into a measured choice ([ADR-0011](adr/0011-size-limits-from-measured-loops.md)) instead of a guess.

## What didn't work (and what changed)
- **Runbooks that asked for something no tool could do.** RB-002 said "identify the largest directories", but `check_disk_usage` returned only a percentage. The model checked the disk and handed the ticket back: across runs 1 to 9 it called `clear_temp_files` at most once per run. Once the check listed each temp folder with its size, it was called 15 to 18 times per run. A runbook written for a person has to be checked against the tools the assistant has.
- **Runbooks that refer to each other.** RB-004 said "follow RB-002 first", but a search for "RB-002" found RB-004, the runbook that mentions it. `search_runbooks` now returns a runbook named by its ID first.
- **Labels that disagreed with the runbooks and with each other.** The access runbooks said to escalate a request with no approval, while the labels expected a hand-back asking for one. Priority labels called a test site outage P2 in one case and P3 in another. The model gave the same wrong priority in every run for 49 of 50 cases, which showed the labels followed rules the prompt never stated. After a review, case by case, 34 labels changed and triage_v3 states the rest; priority accuracy went from 0.47 to 0.89. Every label change is recorded with its reason, because raising a number by changing the labels is only honest when the labels were wrong.
- **A metric that counted harmless steps.** Action-outcome required the exact action sequence, so a runbook search before acting, or a second disk check between two clears, was a miss. It now checks the expected actions in order and any extra write, and ignores extra reads ([ADR-0012](adr/0012-action-outcome-ignores-extra-reads.md)). Tool selection keeps the strict rule, so the extra reads are still visible.
- **Prompt fixes have side effects.** triage_v2 fixed the last missed escalation, but the model then called more tickets "other" and category accuracy fell from 0.89 to 0.86. triage_v3's longer priority rules cost about 800 tokens per ticket.
- **One rule the triage step cannot follow.** triage_v3 says an alert below its runbook's threshold is P4, but triage sees only the ticket, not the runbook, so E-010 and E-030 stay P3 in every run.
- **Placeholder thresholds.** The model-quality thresholds were set before any live run, so every live run failed and a regression would not have stood out. They are now regression floors a few points under the measured runs, with the goals written down separately ([ADR-0013](adr/0013-live-thresholds-are-regression-floors.md)).

## Over-escalation and the ticket gate
About 16 tickets per run are escalated that could have been handed back. In runs 19 to 21, 9 to 11 per run came from the ticket gate, mostly triage confidence just under the 0.70 threshold, and the rest were the model deciding no runbook fits. Lowering the threshold looks like the obvious fix, but the calibration data says otherwise: across runs 22 to 24, triage with a confidence of 0.60 to 0.69 had both category and priority right only 8 times in 20, against 169 in 174 at 0.90 and above. Escalating those tickets is the gate doing its job. The better lever is the triage itself: confidence that tracks accuracy more closely, and the remaining "no runbook fits" cases.

## Model / provider comparison
Only one live model was run: OpenAI `gpt-6-luna`, which also acted as the groundedness judge to keep cost down. The Anthropic adapter is contract-tested against the API's documented response format but has not been run live, and the Azure OpenAI adapter shares the OpenAI code path. The comparison is therefore the mock against one model:

| | Mock LLM | OpenAI `gpt-6-luna` |
|---|---|---|
| What it tests | The pipeline, gates and labels, with fixtures deciding triage and tool choice | The model on the same pipeline |
| Latency p50 / p95 per ticket | 16 / 33 ms | 5.0 / 16.9 s |
| Tokens per ticket | 4,652 (estimated) | 7,221 |
| Cost per 100 tickets | $0 | $0.09 |

At these prices the cost limit per ticket ($0.05) is far above what a ticket uses; the token and step limits are what bind.

## If this were going to production
- Integrations: ticket system (e.g. Jira Service Management), identity (e.g. Entra ID), device management, monitoring
- Real data: anonymisation pipeline + data processing agreement
- Organisational: owners for runbooks, policy reviews, on-call for the assistant itself
- Runbook reviews against the tool catalogue: every step either names a tool that can do it or says it is a human step
- A larger evaluation set: with 100 cases one run varies by 3 to 5 points, which hides small regressions

## What to build next
- **Check the judge.** Label the 25 notes in `evals/labels/groundedness.jsonl`, measure the judge's agreement, and enforce groundedness once it is trustworthy. Ideally the judge is a different provider from the answering model.
- **Run a second provider** live, to fill the comparison and to judge across providers.
- **Triage with the runbook in view**, or a second look after retrieval, so rules such as "below the runbook's threshold" can work.
- **Confidence that tracks accuracy**, so fewer correct triages land just under the ticket gate threshold.
- **A calibration chart** from `evals/results/calibration-openai.csv`, and a confusion matrix for category and priority ([Ch. 7](07-evaluation.md)).
