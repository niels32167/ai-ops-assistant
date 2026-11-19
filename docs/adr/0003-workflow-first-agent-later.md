# ADR-0003: A fixed workflow with one bounded Resolution step that proposes one action at a time

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapters:** [Ch. 1 Use cases](../01-use-case-selection.md) · [Ch. 5 Tools & actions](../05-tools-and-actions.md)

## Context
"Agent" can mean anything from a fixed sequence of LLM calls to a model that picks its own steps in an open loop. The more autonomy a system has, the harder it is to predict, test and audit. But a strictly fixed path cannot follow a runbook like RB-002 (disk space alert). There, whether `clear_temp_files` is the right fix depends on what `check_disk_usage` returns.

## Options considered
1. **Fully autonomous agent.** The model plans and calls tools in a loop until it decides it is done.
2. **Fixed workflow.** Guardrails → triage → ticket gate → retrieve → propose → action gate → act, always in that order, with no room to react to results.
3. **Fixed workflow, one bounded Resolution step, whole plan up front.** The model proposes its complete list of actions at once, and they are approved together.
4. **Fixed workflow, one bounded Resolution step, one action at a time.** The model proposes one action and sees its result before it proposes the next.

## Decision
Option 4. The workflow around the step never changes. Inside the Resolution step:
- Every proposed action goes through the action gate ([ADR-0004](0004-policy-gate-for-actions.md)).
- An approval request pauses the ticket. The step resumes with the approver's answer.
- A denial or a rejection goes back to the model, which can try something else or escalate.
- Hard limits on steps, tokens and cost end the step with an escalation.

The assistant's work on a ticket ends in exactly one of two ways: a **hand-back** (with an internal note) or an **escalation**. The assistant never closes tickets. Analysts do.

## Consequences

Benefits:
- The model can follow check → fix → verify runbooks and react to what the read tools return.
- Each approval request covers a single action whose dry-run is concrete, so an approver can decide in under 30 seconds.
- Every step is traced and evaluated on its own.

Costs and trade-offs:
- A runbook with several writes can produce several approval requests for one ticket.
- Some multi-step problems will hit the step limit and be escalated instead of solved.

Revisit the step limits when evaluation shows that escalations are often solvable with a longer loop. Revisit closing tickets when hand-back data shows analysts close without changes.

## References
- Anthropic: [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
