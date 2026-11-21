# Architecture Decision Records (ADRs)

An ADR is a short document that records **one** important design decision: the context, the options considered, what was chosen and what it costs. Together they explain *why* the system looks the way it does.

Format: a lightweight version of [MADR](https://adr.github.io/madr/), see [`template.md`](template.md). Background: [adr.github.io](https://adr.github.io/).

## Index

| # | Decision | Status |
|---|---|---|
| [0001](0001-provider-agnostic-llm-layer.md) | Provider-agnostic LLM layer: mock + Anthropic + Azure OpenAI | Proposed |
| [0002](0002-rag-over-fine-tuning.md) | Use retrieval (RAG) instead of fine-tuning | Proposed |
| [0003](0003-workflow-first-agent-later.md) | Fixed workflow; one bounded Resolution step, one action at a time | Proposed |
| [0004](0004-policy-gate-for-actions.md) | Two deterministic gates (ticket + action), capped by the mode | Proposed |
| [0005](0005-structured-outputs.md) | All LLM outputs are schema-validated JSON | Proposed |
| [0006](0006-evaluation-in-ci.md) | Evaluation as a CI gate, with separate ticket- and action-outcome labels | Proposed |
| [0007](0007-assistant-works-for-analysts.md) | The assistant works for analysts, not requesters | Proposed |
| [0008](0008-hybrid-retrieval-local-embeddings.md) | Hybrid retrieval from the start, with a local embedding model | Proposed |
| [0009](0009-own-tool-registry-mcp-later.md) | Tools live in our own registry; MCP is a later adapter | Proposed |
| [0010](0010-search-sections-show-whole-runbooks.md) | Search on sections, show the model whole runbooks | Proposed |
| [0011](0011-size-limits-from-measured-loops.md) | Size the per-ticket limits from a measured loop | Proposed |
| [0012](0012-action-outcome-ignores-extra-reads.md) | Action-outcome ignores extra read-only steps | Accepted |
| [0013](0013-live-thresholds-are-regression-floors.md) | Live model-quality thresholds are regression floors | Accepted |

Vocabulary used in these records (escalation, approval request, ticket gate, …) is defined in the project glossary, [`CONTEXT.md`](../../../CONTEXT.md).

## Candidate ADRs (not yet written)
- Tracing and observability stack (see Ch. 9), when that chapter gets built
- Where approvals happen beyond the MVP CLI: API vs. chat tool vs. ticket system (see Ch. 6)

## Writing guidelines
- One decision per ADR, one page max.
- Write the options *honestly*, including the one you didn't pick and why it was reasonable.
- An ADR is never edited after it is accepted; a later ADR *supersedes* it.
