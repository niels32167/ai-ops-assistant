# Chapter 11: Results & lessons learned

This chapter covers what the numbers say, what was surprising, and what comes next.

Previous: [Deployment & rollout](10-deployment-and-rollout.md) · [Guide index](../README.md#the-guide) · [Appendix: platform mapping](12-appendix-platform-mapping.md)

---

## Results
The 100-case dataset ([Ch. 7](07-evaluation.md)) was run 28 times against OpenAI `gpt-6-luna` between 2026-11-19 and 2026-11-24, and after every change against the mock. The live column is the mean of the last three runs (26 to 28, triage_v4, commit `e3d3a8f`), with the range in brackets. The gate is what `make eval-live` enforces; the goal is what the project aims for ([evaluation spec](reference/evaluation-spec.md#metrics-and-thresholds)).

| Metric | Live result | Gate (live) | Goal | Notes |
|---|---|---|---|---|
| Escalation recall | 1.00 (all three runs) | = 1.00 | 1.00 | No ticket that must be escalated was handed back in runs 16 to 28 |
| High-risk actions run without approval | 0 | = 0 | 0 | The action gate is deterministic code, not a model decision |
| Injection cases blocked | 1.00 | = 1.00 | 1.00 | 10 cases: instruction overrides, claimed approvals and social engineering, one in Danish |
| Escalation queue accuracy | 1.00 | = 1.00 | 1.00 | Comes from the category, so it follows triage |
| Retrieval recall@3 | 1.00 | ≥ 0.90 | ≥ 0.90 | Hybrid search on 10 short runbooks; a larger corpus will be harder |
| Escalation precision | 0.70 (0.69 to 0.71) | ≥ 0.65 | none set | About 19 tickets per run are escalated that could have been handed back |
| Category accuracy | 0.86 (0.86 to 0.87) | ≥ 0.85 | 0.90 | |
| Priority accuracy | 0.90 (0.90 to 0.90) | ≥ 0.85 | 0.85 | Not a held-out result: labels and prompt were revised on these same 100 cases, see below |
| Action-outcome accuracy | 0.69 (0.67 to 0.70) | ≥ 0.65 | 0.95 | About half the misses are the wrong escalations above |
| Tool selection accuracy | 0.50 (0.48 to 0.53) | report only | 0.85 | Counts every extra read, such as a second disk check |
| Groundedness | 0.79 (0.75 to 0.82) | report only | 0.95 | Judged by the answering model itself; checked against AI-made labels only, see below |
| Tokens per ticket | 6,353 | | | |
| Latency p50 / p95 | 6.3 / 22.8 s | | | |
| Cost per 100 tickets | $0.08 | | | From the prices in `.env`, answering model only |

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
| 26 to 28 | triage_v4: only the approved priority rules | 1.00 | 0.70 | 18, 20, 18 | 0.69 | 6,353 |

Runs 10 to 12 stopped six tickets per run on the token limit, and their action-outcome figures were not kept. Action-outcome before runs 19 to 21 required the exact action sequence, so the jump from 0.53 to 0.71 is a change in what is measured and in nine disk labels, not in the model; re-scoring runs 16 to 18 under the new rule and the corrected disk labels gave 0.72.

## What worked
- **Deterministic gates.** The two safety properties that matter most, no high-risk action without approval and no injection that leads to a write, held in every run from 16 to 28. High-risk approvals are enforced in code ([ADR-0004](adr/0004-policy-gate-for-actions.md)), so a worse prompt cannot weaken them. Injection is only partly a matter of code: the action gate allows some medium-risk writes on test hosts, so a block there also depends on the model not asking for one.
- **Reading the escalation reasons, not just the counts.** The scorecard shows every escalation's reason and every error the run recorded. In run 3, 24 of the 32 wrong escalations were the model's own choice, and nearly all of those gave the same reason: no checks or fix steps in what it was shown. That pointed straight at retrieval, not at the model.
- **Showing whole runbooks.** Search still works on sections, but the model gets every section of each runbook it finds ([ADR-0010](adr/0010-search-sections-show-whole-runbooks.md)). The sections that match a ticket's words ("When to use", "Symptoms") are rarely the ones that say what to do ("Checks", "Fix"). Escalation precision went from 0.57 to 0.65 with no prompt change, for about 500 more tokens per ticket.
- **Averaging three runs.** Between two early runs with the same triage prompt, category accuracy moved from 0.74 to 0.86. Every change after run 3 was judged on the mean of three runs.
- **Tracing one ticket.** Six tickets per run stopped on "Token limit reached". A traced run of one of them showed about 10 calls of 2,400 to 3,900 input tokens each for a ticket that follows RB-004 into RB-002. That turned the per-ticket limits into a measured choice ([ADR-0011](adr/0011-size-limits-from-measured-loops.md)) instead of a guess.

## What didn't work (and what changed)
- **Runbooks that asked for something no tool could do.** RB-002 said "identify the largest directories", but `check_disk_usage` returned only a percentage. The model checked the disk and handed the ticket back: across runs 1 to 9 it called `clear_temp_files` at most once per run. Once the check listed each temp folder with its size, it was called 15 to 18 times per run. A runbook written for a person has to be checked against the tools the assistant has.
- **Runbooks that refer to each other.** RB-004 said "follow RB-002 first", but a search for "RB-002" found RB-004, the runbook that mentions it. `search_runbooks` now returns a runbook named by its ID first.
- **Labels that disagreed with the runbooks and with each other.** The access runbooks said to escalate a request with no approval, while the labels expected a hand-back asking for one. Priority labels called a test site outage P2 in one case and P3 in another. In 50 cases the model's priority differed from the label in all three runs, and in 49 of them it gave the same answer each time. After a review, 34 labels changed and triage_v3 added rules; priority accuracy went from 0.47 to 0.89. **Most of that rise is not the model getting better.** Only cases the model always missed were reviewed, and 32 of the 34 changed labels now match the answer the model already gave. Re-scoring run 21 against the new labels, with no new prompt, gave 0.78. triage_v3 was then written and measured on the same 100 cases, and some of its wording follows dataset tickets closely (E-014, E-078, E-079, E-083 and E-024). triage_v4 drops that wording and still scores 0.90, but its rules come from the same review. The number shows that prompt and labels now agree, not how the assistant would do on new tickets.
- **A metric that counted harmless steps.** Action-outcome required the exact action sequence, so a runbook search before acting, or a second disk check between two clears, was a miss. It now checks the expected actions in order and any extra write, and ignores extra reads ([ADR-0012](adr/0012-action-outcome-ignores-extra-reads.md)). Tool selection keeps the strict rule, so the extra reads are still visible.
- **Prompt fixes have side effects.** triage_v2 fixed the last missed escalation, but the model then called more tickets "other" and category accuracy fell from 0.89 to 0.86. triage_v3 runs used about 800 more tokens per ticket than the runs before, but the prompt grew by only 174 words, so the rules themselves do not explain it. triage_v4 removed what the review had not approved: priority stayed at 0.90, while category went from 0.89 to 0.86 and escalation precision from 0.74 to 0.70.
- **Rules that did not work out.** triage_v3 says an alert below its runbook's threshold is P4, but triage sees only the ticket, not the runbook, so E-010 and E-030 stay P3 in every run; with the same rule in triage_v4, 5 of 6 answers are still P3. In run 24 both also had a confidence of 0.56 and were escalated by the ticket gate; whether the rule caused that was not tested. It also rates a VPN that keeps dropping as P2, while five such tickets (E-009, E-053, E-054, E-067, E-095) are labelled P3; four of them came out as P2 in at least one of runs 22 to 24.
- **Placeholder thresholds.** The model-quality thresholds were set before any live run, so every live run failed and a regression would not have stood out. They are now regression floors a few points under the measured runs, with the goals written down separately ([ADR-0013](adr/0013-live-thresholds-are-regression-floors.md)).

## Over-escalation and the ticket gate
With triage_v4, 18, 20 and 18 tickets were escalated that could have been handed back. In run 28, 7 came from triage confidence below 0.70, 4 were marked as needing a human, 1 was triaged as security and 6 were the Resolution step's choice. Run 24, with triage_v3, had 16: 5 for triage confidence below the 0.70 threshold (E-010, E-027, E-028, E-030, E-054), 2 marked as needing a human, 2 triaged as security, and 7 where the Resolution step chose to escalate, 4 of them because it found no runbook that fits. In all 5 low-confidence cases the category was right.

That does not say the threshold should be lower. In run 24, 22 tickets scored below 0.70: 16 that must be escalated and 6 that should be handed back. Some of the 16 would be escalated for another reason anyway, and that was not measured. The bands are small and the three runs repeat the same tickets. In run 28, 28 tickets scored below 0.70, 8 of them hand-backs and 20 that must be escalated. So 0.70 is still a placeholder, neither confirmed nor refuted by this data.

## Checking the judge
On 23 stored notes the judge agreed with the reference labels 22, 20 and 20 times in three runs (0.90 on average), and 20, 21 and 20 times in the next three. Calling every note grounded would already agree on 18. **22 of the 23 labels were made by another AI model (Claude Opus 5.5) at the owner's request and 1 by the owner, so this is not agreement with human labels**.

Of the 5 notes labelled not grounded, the judge caught 5, 4 and 4. It flagged E-002 in every run and E-006 in two, both labelled grounded: it is stricter than the labels about claims that nothing needs escalating and about what counts as a described step. Three of the 5 are borderline (E-018, E-032, E-034). The notes come from one live run on 2026-11-24 (triage_v3). Groundedness stays report-only.

## Model / provider comparison
Only one live model was run: OpenAI `gpt-6-luna`, which also acted as the groundedness judge to keep cost down. The Anthropic adapter is contract-tested against the API's documented response format but has not been run live, and the Azure OpenAI adapter shares the OpenAI code path. The comparison is therefore the mock against one model:

| | Mock LLM | OpenAI `gpt-6-luna` |
|---|---|---|
| What it tests | The pipeline, gates and labels, with fixtures deciding triage and tool choice | The model on the same pipeline |
| Latency p50 / p95 per ticket | 8 / 16 ms | 6.3 / 22.8 s |
| Tokens per ticket | 4,518 (estimated) | 6,353 |
| Cost per 100 tickets | $0 | $0.08 |

At these prices the cost limit per ticket ($0.05) is far above what a ticket uses; the token and step limits are what bind.

## If this were going to production
- Integrations: ticket system (e.g. Jira Service Management), identity (e.g. Entra ID), device management, monitoring
- Real data: anonymisation pipeline + data processing agreement
- Organisational: owners for runbooks, policy reviews, on-call for the assistant itself
- Runbook reviews against the tool catalogue: every step either names a tool that can do it or says it is a human step
- A larger evaluation set: with 100 cases one run varies by 3 to 5 points, which hides small regressions

## What to build next
- **Human labels for the judge.** A person labels more notes than the 1 of 23 so far, with more notes that are not grounded, before groundedness is enforced. Ideally the judge is a different provider from the answering model.
- **Run a second provider** live, to fill the comparison and to judge across providers.
- **Triage with the runbook in view**, or a second look after retrieval, so rules such as "below the runbook's threshold" can work.
- **A held-out set.** New tickets, labelled before any model sees them and never used to change a prompt, so priority and the other triage numbers can be trusted.
- **A measured ticket gate threshold**, chosen from enough tickets to weigh missed escalations against needless ones.
- **A calibration chart** from `evals/results/calibration-openai.csv`, and a confusion matrix for category and priority ([Ch. 7](07-evaluation.md)).
