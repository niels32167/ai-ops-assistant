# ADR-0005: All LLM outputs are schema-validated JSON

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 4 Prompts & structured output](../04-prompts-and-structured-output.md)

## Context
Both gates, the tools and the metrics need fields they can rely on: category, priority, triage confidence, `needs_human`, the proposed tool and its arguments. These are what ticket-gate and action-gate decisions are based on, so a field the code can't parse is a safety problem, not just a quality problem.

## Options considered
1. **Free text parsed with regex.** Brittle.
2. **Only the provider's own JSON or tool-calling modes.** Reliable, but ties the code to one provider's API shape ([ADR-0001](0001-provider-agnostic-llm-layer.md)).
3. **Our own schemas (Pydantic models),** requested through each provider's best available mechanism and always validated in our own code.

## Decision
Option 3. Schemas are defined once ([data model](../reference/architecture-spec.md#2-data-model)). If validation fails, the call is retried once with the validation error included. If it fails again, the ticket is escalated.

## Consequences

Benefits:
- Outputs can be tested with exact-match metrics.
- Invalid output never reaches either gate or any tool.

Costs and trade-offs:
- Very rigid schemas can make free-text answers worse, so free-text fields (`rationale`, the internal note) are kept wherever humans read them.
