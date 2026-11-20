# ADR-0010: Search on sections, show the model whole runbooks

- **Status:** Proposed
- **Date:** 2026-11-20
- **Related chapter:** [Ch. 3 Knowledge layer](../03-knowledge-layer.md)

## Context
Runbooks are chunked by section ([Ch. 3](../03-knowledge-layer.md)), and retrieval returns the top 3 sections. Until now the Resolution step saw exactly those 3 sections, and the `search_runbooks` tool returned 3 sections too.

The best-matching sections of a runbook are usually "When to use", "Symptoms" and "Escalate when", because they describe the problem in the words a ticket uses. The sections the model needs in order to act, "Checks" and "Fix", describe commands and rarely match. In live evaluation run 3 (gpt-6-luna, 100 cases), 32 tickets were escalated that should have been handed back. 24 of those were the model's own choice, and nearly every reason said the retrieved runbook had no checks or fix steps, or that a search found nothing more. No LLM call failed and no limit was hit.

## Options considered
1. **Keep showing the top 3 sections.** Smallest prompt, but the model often cannot see the steps it is asked to follow.
2. **Retrieve more sections** (a larger k). More of the right runbook gets in, but so do sections of unrelated runbooks, and there is still no guarantee that Checks and Fix are among them.
3. **Add a `get_runbook` tool.** The model fetches a whole runbook when it needs one. Costs a turn, and only helps when the model decides to call it.
4. **Show every section of each runbook among the top 3 hits.** Search stays on sections; what the model sees is the whole runbook, in file order.

## Decision
Option 4, for both the retrieval before the Resolution step and the `search_runbooks` tool. A runbook is short (1.0 to 1.6 KB, about 300 to 400 tokens), and its sections only make sense together: the "When to use" section that matched points at the "Checks" and "Fix" sections that did not. Search keeps working on sections, so recall@3 still measures the retriever itself, and section chunk IDs stay the unit the model cites.

## Consequences
Benefits:
- The model sees the checks, the fix, the verification and the escalation criteria of every runbook retrieval found.
- One rule for both paths: `whole_runbooks()` in `knowledge/retriever.py`.
- No prompt change, so a live comparison measures the retrieval change alone.

Costs and trade-offs:
- More input tokens on every Resolution step call: up to 3 runbooks, roughly 1,000 tokens, repeated each turn. Run 3 averaged 4,575 tokens per ticket against a limit of 20,000, so a long loop gets closer to the token limit.
- An unrelated runbook with one section in the top 3 now comes in whole, which is more text to ignore.
- The audit trail's retrieval step still records the matched sections and their scores; the full set the model saw follows from those and the index.

What would make us revisit this: runbooks growing much longer than a page, the token limit stopping tickets in live runs, or averaged live runs showing no gain in escalation precision over option 1.
