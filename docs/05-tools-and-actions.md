# Chapter 5: Tools & actions

This chapter covers how to let an AI *do* things without giving it the keys to everything.

Previous: [Prompts](04-prompts-and-structured-output.md) · [Guide index](../README.md#the-guide) · Next: [Human-in-the-loop](06-human-in-the-loop.md)

---

## Why this matters
Reading and answering is useful; *acting* is where the time savings are, and where the risk is.

## Key concepts
- **Tool = a narrow, well-described function** the model can request (`restart_service(host, service)`), not a shell.
- **Proposed action:** the model's request to call one tool with specific arguments. *Every* proposed action passes the action gate, including read tools and comments on tickets.
- **One action at a time:** in the Resolution step the model proposes one action, sees its result, then proposes the next ([ADR-0003](adr/0003-workflow-first-agent-later.md)).
- **Least privilege:** each tool has its own minimal permissions; there is no generic "run command" tool.
- **Risk levels:** `read` · `low` · `medium` · `high`. They are set by humans in the tool registry, never by the model, and they are the only risk the action gate uses.
- **Dry-run first:** every write action is dry-run before the action gate, so the gate, the approver and the audit log all see what *would* change.
- **Idempotency & rollback:** prefer actions that are safe to repeat and easy to undo.

```mermaid
flowchart LR
    M[Model proposes<br/>one action] --> V[Validate args<br/>schema + allow-lists]
    V -->|invalid| M
    V --> D[Dry-run<br/>writes only]
    D -->|fails| M
    D --> P{Action gate<br/>capped by mode}
    P -->|allowed| E[Execute]
    P -->|approval request| H[Approver] -->|approve| E
    H -->|reject| M
    H -->|edit| V
    P -->|denial| M
    E -->|result| M
    E --> L[(Audit log)]
```

## Tool catalogue (simulated)
What the action gate decides in `act` mode. In `suggest` mode every write becomes an approval request; in `shadow` mode no write runs at all.

| Tool | Risk level | Action gate in `act` mode |
|---|---|---|
| `search_runbooks` | read | allowed |
| `get_ticket` | read | allowed (current ticket only) |
| `get_service_status` | read | allowed |
| `check_disk_usage` | read | allowed |
| `post_ticket_comment` (internal note) | low | allowed |
| `post_ticket_comment` (public reply) | low | approval request, always ([ADR-0007](adr/0007-assistant-works-for-analysts.md)) |
| `clear_temp_files` | medium | allowed on non-prod, approval request on prod |
| `restart_service` | medium | allowed on non-prod, approval request on prod |
| `add_user_to_group` | high | approval request, always; denial for deny-listed groups |
| `reset_mfa` | high | approval request, always |

Full spec: [`docs/reference/tool-catalogue.md`](reference/tool-catalogue.md)

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Who decides risk | Model · humans in config | **Humans in config** | Model output is untrusted ([ADR-0004](adr/0004-policy-gate-for-actions.md)) |
| What is gated | Writes only · every tool call | **Every tool call** | Reads can leak data too (e.g. another user's ticket); one path to audit |
| Sequencing | Whole plan up front · one action at a time | **One action at a time** | The fix depends on what the checks return ([ADR-0003](adr/0003-workflow-first-agent-later.md)) |
| Real vs. simulated infra | Real VMs · simulator | **Simulator** | Anyone can run the repo safely |
| Tool protocol | Provider-native only · own registry · MCP server | **Own registry, provider function calling; MCP adapter later** | The action gate sits in-process in front of every call ([ADR-0009](adr/0009-own-tool-registry-mcp-later.md)) |

## Build it
1. [`tools/registry.py`](reference/tool-catalogue.md): tool definitions, JSON schemas, risk levels, allow-lists
2. [`tools/simulated_env.py`](reference/tool-catalogue.md#simulated-environment): fake hosts, services, users, groups
3. Argument validation with allow-lists (e.g. only known hostnames)
4. Dry-run support on every write tool

## Checklist
- [ ] No tool accepts free-form commands
- [ ] Every write tool supports dry-run
- [ ] Risk levels live in config, reviewed like code
- [ ] There is no code path from the model to a tool that skips the action gate
