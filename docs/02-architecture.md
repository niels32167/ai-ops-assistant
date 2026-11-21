# Chapter 2: Architecture

This chapter covers the components, how a ticket flows through them, and where the trust boundaries are.

Previous: [Use cases](01-use-case-selection.md) · [Guide index](../README.md#the-guide) · Next: [Knowledge layer](03-knowledge-layer.md)

---

## Why this matters
An LLM is one component among many. Most of the reliability and safety comes from the code *around* it.

## Components

| Component | Responsibility | Deterministic? | Code |
|---|---|---|---|
| Intake & guardrails | Normalise input, redact PII, flag injection attempts | Yes | `guardrails/` *(planned)* |
| Triage | Classify ticket → category, priority, triage confidence, `needs_human` | No (LLM) | `workflow/triage.py` *(planned)* |
| Ticket gate | Decide: may this ticket be automated at all, or must it be escalated? | Yes | [`policy/ticket_gate.py`](reference/policy-spec.md#ticket-gate) |
| Knowledge base | Retrieve relevant runbook sections | Yes (+ embeddings) | `knowledge/` *(planned)* |
| Resolution step | Propose the next action, one at a time | No (LLM) | `workflow/resolution.py` *(planned)* |
| Orchestrator | Run the fixed workflow and the Resolution step loop; enforce limits | Yes | `workflow/orchestrator.py` *(planned)* |
| Tool registry | Validate arguments, dry-run, execute on (simulated) infrastructure | Yes | [`tools/`](reference/tool-catalogue.md) |
| Action gate | Decide per proposed action: allowed, approval request, or denial | Yes | [`policy/action_gate.py`](reference/policy-spec.md#action-gate) |
| Approval queue | Hold approval requests for an approver | Yes | `cli.py` *(planned)* |
| Audit log | Append-only record of everything | Yes | `audit/` *(planned)* |

## Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant T as Ticket system
    participant G as Guardrails
    participant O as Orchestrator
    participant L as LLM
    participant TG as Ticket gate
    participant K as Knowledge base
    participant R as Tool registry
    participant AG as Action gate
    participant H as Approver
    T->>G: new ticket
    G->>O: redacted ticket (+ risk flags)
    O->>L: triage (JSON schema)
    L-->>O: category, priority, triage confidence, needs_human
    O->>TG: evaluate(triage, flags)
    alt escalation
        TG-->>O: escalation → queue
    else proceed
        O->>K: search runbooks
        K-->>O: top-k sections
        loop Resolution step (max steps / tokens / cost)
            O->>L: next action? (runbooks, results so far)
            L-->>O: one proposed action, or done
            O->>R: validate args + dry-run (writes)
            O->>AG: evaluate(action, risk level, target, mode)
            alt allowed
                O->>R: execute
            else approval request
                O->>H: approval request (+ dry-run, evidence)
                H-->>O: approve / reject / edit / timeout
            else denial
                AG-->>O: denial (fed back to the model)
            end
            R-->>O: result (fed back to the model)
        end
    end
    O->>R: post_ticket_comment (internal note) via the action gate
    Note over O,T: Outcome: hand-back or escalation. The assistant never closes tickets.
```

Every write to the ticket system, the final internal note included, is a tool call through the action gate. There is no side channel ([ADR-0004](adr/0004-policy-gate-for-actions.md)).

## Trust boundaries
```mermaid
flowchart TB
    subgraph Untrusted
        TK[Ticket text]
        RB[Runbook content]
    end
    subgraph "Probabilistic (LLM)"
        LLM[Model output]
    end
    subgraph "Trusted (deterministic code)"
        TGATE[Ticket gate]
        AGATE[Action gate]
        TOOLS[Tool implementations]
        AUD[Audit log]
    end
    TK --> LLM
    RB --> LLM
    LLM -->|triage result| TGATE
    LLM -->|proposal only| AGATE
    AGATE --> TOOLS
    TGATE --> AUD
    AGATE --> AUD
```
**Rule:** nothing crosses from the LLM to the tools without passing the action gate, and nothing enters the Resolution step without passing the ticket gate. Model output is treated as *untrusted input*.

## Key decisions
| # | Decision | ADR |
|---|---|---|
| 1 | Provider-agnostic LLM layer: mock + Anthropic + Azure OpenAI | [ADR-0001](adr/0001-provider-agnostic-llm-layer.md) |
| 2 | Retrieval (RAG) instead of fine-tuning | [ADR-0002](adr/0002-rag-over-fine-tuning.md) |
| 3 | Fixed workflow; one bounded Resolution step, one action at a time | [ADR-0003](adr/0003-workflow-first-agent-later.md) |
| 4 | Two deterministic gates (ticket + action), capped by the mode | [ADR-0004](adr/0004-policy-gate-for-actions.md) |
| 5 | Structured (JSON-schema) outputs | [ADR-0005](adr/0005-structured-outputs.md) |
| 6 | Evaluation as a CI gate | [ADR-0006](adr/0006-evaluation-in-ci.md) |
| 7 | The assistant works for analysts, not requesters | [ADR-0007](adr/0007-assistant-works-for-analysts.md) |
| 8 | Hybrid retrieval with a local embedding model | [ADR-0008](adr/0008-hybrid-retrieval-local-embeddings.md) |
| 9 | Own tool registry; MCP as a later adapter | [ADR-0009](adr/0009-own-tool-registry-mcp-later.md) |
| 10 | Search on sections, show the model whole runbooks | [ADR-0010](adr/0010-search-sections-show-whole-runbooks.md) |
| 11 | Size the per-ticket limits from a measured loop | [ADR-0011](adr/0011-size-limits-from-measured-loops.md) |
| 12 | Action-outcome ignores extra read-only steps | [ADR-0012](adr/0012-action-outcome-ignores-extra-reads.md) |
| 13 | Live model-quality thresholds are regression floors | [ADR-0013](adr/0013-live-thresholds-are-regression-floors.md) |

## Further reading
- [Full architecture spec](reference/architecture-spec.md): interfaces, data model, error handling
- [Glossary](../../CONTEXT.md): the project's vocabulary
- [C4 model](https://c4model.com/) for drawing architecture diagrams at the right level of detail
