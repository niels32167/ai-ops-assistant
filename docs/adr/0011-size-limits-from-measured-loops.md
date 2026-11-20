# ADR-0011: Size the per-ticket limits from a measured loop

- **Status:** Proposed
- **Date:** 2026-11-20
- **Related chapter:** [Ch. 8 Security and compliance](../08-security-and-compliance.md)

## Context
Every ticket has three hard limits: Resolution step turns, tokens and cost. Exceeding one stops the ticket and escalates it with what was done so far. The defaults were 8 turns, 20,000 tokens and $0.05; the architecture spec calls its values illustrative, and none had been checked against a real model.

Once the model could follow a runbook all the way (whole runbooks in ADR-0010, search by runbook ID, temp folder sizes in `check_disk_usage`), live runs 10 to 12 stopped the same 6 tickets on "Token limit reached" in every run. A traced live run of E-035 (nginx stopped on app-test-01, disk at 93 %) shows why:

- Each Resolution step call sends 2,400 to 3,900 input tokens: the prompt, the tool definitions, up to 3 whole runbooks and the turns so far. Output is 60 to 600 tokens.
- RB-004 with RB-002 first takes about 10 calls: service status, disk check, a search for RB-002, two temp folder clears, a disk check, the restart, a status check and the final hand-back.
- 7 calls already used 24,800 tokens; the full loop comes to about 38,000. The step limit counts the final hand-back too, so 8 turns would also stop it.

## Options considered
1. **Keep the limits and shrink each call.** For example, stop re-sending runbooks after the first turn. Saves tokens, but the model loses the runbook it is following, and the step limit still stops the loop.
2. **Keep the limits and let these tickets escalate.** Safe, but it turns ordinary two-runbook tickets into escalations, which is the opposite of what the assistant is for.
3. **Size the limits from the measured loop.** 12 turns and 50,000 tokens; the cost limit stays at $0.05.

## Decision
Option 3. The limits exist to stop runaway loops and runaway cost, not normal work. 12 turns leave room for two retries on a 10-turn loop. 50,000 tokens leave about 30 % headroom over the measured 38,000. At the configured prices 50,000 tokens cost well under $0.001, so the $0.05 cost limit stays the guard against spend. All three can still be set with `MAX_STEPS`, `MAX_TOKENS_PER_TICKET` and `MAX_COST_PER_TICKET`.

## Consequences
Benefits:
- Tickets that follow one runbook into another can finish instead of escalating on a limit.
- The defaults now come from a trace and are pinned by a test, so a change is a visible decision.

Costs and trade-offs:
- A model that loops without making progress runs up to 12 turns before it stops, instead of 8.
- A pricier model would reach the cost limit sooner than the token limit; the cost limit then decides.

What would make us revisit this: tickets hitting the new limits in live runs, longer runbook chains, or a model whose prices make $0.05 the binding limit for normal tickets.
