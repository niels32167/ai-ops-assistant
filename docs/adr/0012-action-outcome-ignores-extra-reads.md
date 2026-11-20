# ADR-0012: Action-outcome ignores extra read-only steps

- **Status:** Accepted
- **Date:** 2026-11-20
- **Related chapter:** [Ch. 7 Evaluation](../07-evaluation.md)

## Context
Action-outcome accuracy compared the whole sequence of proposed actions, with each action gate outcome, against the case's `expected_actions`. In live runs 16 to 18 (gpt-6-luna, 100 cases) it scored 0.53, against a threshold of 0.95. Most misses were steps the runbooks allow and that change nothing:

- a `search_runbooks` call for RB-002 before following it from RB-004,
- a second `check_disk_usage` between two temp folder clears,
- a `get_ticket` call before handing a ticket back.

Under the exact rule these count the same as an action that should not have happened. The metric then says little about what it is meant to measure: whether the assistant changes the right things, in the right order, with the right gate outcome.

## Options considered
1. **Keep the exact sequence.** Simple and strict, but extra reads hide the misses that matter.
2. **Compare only the writes.** Ignores every read, so a case that expects a check before a clear passes without the check.
3. **Expected actions in order, plus nothing else that changes anything.** The expected actions, reads included, must appear in order with their gate outcomes. Other read-only calls in between are ignored. Any extra or missing write is a miss.

## Decision
Option 3. Read-only tools are the ones listed under `read_tools` in `evals/thresholds.yaml`, the eval's own list, kept apart from the tool registry. Tool selection accuracy keeps the exact rule, so extra reads still show up there as a model-quality signal.

## Consequences
Benefits:
- Action-outcome measures changes and their gate outcomes, which is what the safety review cares about.
- Re-scoring the saved scorecards of runs 16 to 18 with the new rule gives 0.69, up from 0.53, with no new model calls.

Costs and trade-offs:
- A model that reads far more than it needs to still passes action-outcome. Tool selection accuracy and the per-ticket limits ([ADR-0011](0011-size-limits-from-measured-loops.md)) are what catch that.
- A denied read, such as `check_disk_usage` on a forbidden host, counts only when the case expects it.

The re-scoring also showed that 9 disk cases on app-test-01 expected only one temp folder to be cleared. After `/var/tmp` the disk is still at 81 %, above RB-002's 75 % target, so RB-002 asks for `/tmp` too. The model cleared both in 11 of 12 runs of the plain disk cases, and in 7 of 15 runs of the cases where RB-004 sends it to RB-002 first. Those labels and their mock fixtures now expect both clears. With that change, runs 16 to 18 re-score at 0.74, 0.73 and 0.69.

What would make us revisit this: a read tool that has side effects, or reads that cost enough to matter.
