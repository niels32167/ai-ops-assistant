# Architecture specification

> Status: **Draft**. Overview and diagrams are in [Chapter 2](../02-architecture.md); this page holds the details. Terms are defined in the [glossary](../../../CONTEXT.md).

## 1. Components and interfaces

| Component | Input | Output | Notes |
|---|---|---|---|
| Guardrails (intake) | Raw ticket | Redacted ticket + risk flags | Deterministic; runs before any LLM call |
| LLM interface | Messages, optional schema, optional tools | Validated result, token usage, latency | Adapters: mock, Anthropic, Azure OpenAI ([ADR-0001](../adr/0001-provider-agnostic-llm-layer.md)) |
| Triage | Redacted ticket | `TriageResult` | Prompt `triage_v*` |
| Ticket gate | `TriageResult`, risk flags | `TicketGateDecision` | Deterministic; reads [policy config](policy-spec.md#ticket-gate) |
| Retriever | Query text, filters | List of `RunbookChunk` with scores | Hybrid: BM25 + local embedding model ([ADR-0008](../adr/0008-hybrid-retrieval-local-embeddings.md)) |
| Resolution step | Ticket, `TriageResult`, runbook chunks, tool results so far | One `ProposedAction`, or a hand-back note, or an escalation | Model chooses the next step; prompt `resolve_v*` ([ADR-0003](../adr/0003-workflow-first-agent-later.md)) |
| Orchestrator | Ticket | `TicketOutcome` | Runs the fixed workflow and the Resolution step loop; enforces max steps / tokens / cost per ticket |
| Tool registry | `ProposedAction` | Validated args, dry-run result, `ToolResult` | Schemas, risk levels, allow-lists, dry-run ([tool catalogue](tool-catalogue.md), [ADR-0009](../adr/0009-own-tool-registry-mcp-later.md)) |
| Action gate | `ProposedAction`, tool risk level, target env, mode | `ActionGateDecision` | Deterministic; reads [policy config](policy-spec.md#action-gate) |
| Approval queue | `ApprovalRequest` | Approved / rejected / edited action, or timeout | CLI in the MVP; HTTP API later |
| Audit log | Events from all components | Append-only records | Never updated or deleted |

## 2. Data model

### Ticket
| Field | Type | Notes |
|---|---|---|
| `id` | string | e.g. `T-1042` |
| `created_at` | timestamp | |
| `requester` | string | Pseudonymised user ID, or `monitoring` |
| `subject` | string | |
| `body` | string | Untrusted text |
| `channel` | enum | email · portal · chat · monitoring |
| `language` | string | ISO code, detected |

### TriageResult
| Field | Type | Notes |
|---|---|---|
| `category` | enum | access · hardware · software · network · infrastructure · security · hr · legal · other |
| `priority` | enum | P1 · P2 · P3 · P4 |
| `confidence` | float 0–1 | The triage confidence: calibrated against eval data (Ch. 7); used only by the ticket gate |
| `needs_human` | bool | The model's own "I'm not sure / out of scope" signal → escalation at the ticket gate |
| `rationale` | string | 1–2 sentences, shown to analysts |
| `suggested_runbook_ids` | list of string | |

### TicketGateDecision
| Field | Type | Notes |
|---|---|---|
| `outcome` | enum | proceed · escalation |
| `queue` | string | Target queue when `outcome = escalation` |
| `rule_id` | string | Which ticket-gate rule fired |
| `explanation` | string | Human-readable |

### RunbookChunk
| Field | Type | Notes |
|---|---|---|
| `chunk_id` | string | `<runbook_id>#<section>` |
| `runbook_id`, `title`, `section` | string | |
| `text` | string | |
| `systems`, `tags` | list of string | Metadata for filtering |
| `owner`, `last_reviewed` | string, date | Freshness checks |

Runbooks deliberately have **no risk level**. Risk belongs to tools only ([ADR-0004](../adr/0004-policy-gate-for-actions.md)).

### ProposedAction
| Field | Type | Notes |
|---|---|---|
| `tool` | string | Must exist in the tool registry |
| `args` | object | Validated against the tool's schema + allow-lists |
| `reason` | string | Why the model proposes it |
| `source_chunk_ids` | list of string | Runbook evidence |

### ActionGateDecision
| Field | Type | Notes |
|---|---|---|
| `outcome` | enum | allowed · approval_request · denial |
| `rule_id` | string | Which action-gate rule fired |
| `rule_outcome` | enum | What the rule decided before the mode ceiling |
| `capped_by_mode` | bool | True when the mode made the outcome stricter than the rule |
| `explanation` | string | Human-readable |

### ApprovalRequest
| Field | Type | Notes |
|---|---|---|
| `id`, `ticket_id` | string | |
| `requester` | string | The ticket's requester, who may never approve it |
| `ticket_summary` | string | Redacted |
| `action` | `ProposedAction` | Includes the model's reason and cited chunks |
| `dry_run` | object | Dry-run output of the tool |
| `risk` | enum | The tool's risk level |
| `triage_confidence` | float | Shown to the approver; never used by the action gate |
| `rule_id` | string | The action-gate rule that fired |
| `created_at` | timestamp | Start of the timeout |
| `status` | enum | pending · approved · rejected · edited · timed_out |
| `approver` | string | `human:<id>`; never the requester |
| `reason` | string | Required for rejections |
| `edited_args` | object | The approver's arguments for an edit |

### TicketOutcome
| Field | Type | Notes |
|---|---|---|
| `ticket_id` | string | |
| `outcome` | enum | hand_back · escalation · awaiting_approval. Only the first two are endings; `awaiting_approval` means the ticket is paused on an approval request |
| `queue` | string | For escalations |
| `internal_note` | string | What was done, cited runbooks, suggested next step |
| `actions` | list of `ActionRecord` | Each proposed action with its decision and result |

### ActionRecord
| Field | Type | Notes |
|---|---|---|
| `action` | `ProposedAction` | |
| `decision` | `ActionGateDecision` | |
| `result` | `ToolResult` | `{ok, output}`; empty when the action did not run |
| `approver` | string | `human:<id>` when a human approved or edited it |

### AuditEvent
| Field | Type | Notes |
|---|---|---|
| `ts`, `trace_id`, `ticket_id` | | `trace_id` links all events for one ticket |
| `step` | enum | intake · triage · ticket_gate · retrieval · proposal · dry_run · action_gate · approval · tool · error · outcome |
| `mode` | enum | shadow · suggest · act |
| `model`, `prompt_version` | string | For LLM steps |
| `payload` | object | Step-specific, already redacted |
| `actor` | string | `system`, `llm:<model>` or `human:<id>` |

## 3. Error handling
| Failure | Behaviour |
|---|---|
| LLM timeout / API error | Retry with backoff (max 2) → escalation, log error |
| Invalid structured output | One retry including the validation error → escalation |
| Retrieval returns nothing relevant | Escalation with internal note "no runbook found"; never guess |
| Argument validation or dry-run fails | Returned to the model as a tool error (nothing changed yet) |
| Read tool fails | Returned to the model as a tool error |
| Write tool fails during execution | Stop → escalation with the tool output in the internal note; write actions are never retried automatically |
| Approval request times out | Escalation |
| Budget exceeded (steps/tokens/cost) | Stop → escalation |

## 4. Configuration
| Setting | Example | Notes |
|---|---|---|
| `LLM_PROVIDER` | mock · anthropic · openai · azure_openai | [ADR-0001](../adr/0001-provider-agnostic-llm-layer.md) |
| `LLM_MODEL` | provider-specific | Anthropic: `claude-opus-5-5` by default. OpenAI: required. Azure: the deployment name |
| `LLM_PRICE_INPUT_PER_MTOK`, `LLM_PRICE_OUTPUT_PER_MTOK` | 2.0, 8.0 | OpenAI and Azure only, in US dollars per million tokens; required so the cost limit works |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_VERSION` | `https://<resource>.openai.azure.com` | Azure only. The adapter uses the Responses API, so the API version must include it |
| `LLM_TIMEOUT_SECONDS` | 60 | Per call; timeouts are retried by the interface, not the SDK |
| `MODE` | shadow · suggest · act | Kill switch = `shadow` ([policy spec](policy-spec.md#mode-ceiling)) |
| `MAX_STEPS`, `MAX_TOKENS_PER_TICKET`, `MAX_COST_PER_TICKET` | 5, 20 000, 0.05 | Illustrative values |
| `EMBEDDING_MODEL` | small local sentence-transformer | Downloaded once at `make setup` |
| Secrets | via environment / secret store | Never committed |

## 5. Planned code layout
> Not implemented yet. This is the target structure the chapters refer to.

```text
src/opsassistant/
├── models.py              # data model above
├── config.py              # settings loading
├── llm/                   # interface + adapters (mock, anthropic, azure_openai)
├── knowledge/             # ingest.py, retriever.py (BM25 + local embeddings)
├── workflow/              # triage.py, resolution.py, orchestrator.py, prompts/
├── tools/                 # registry.py, simulated_env.py
├── policy/                # ticket_gate.py, action_gate.py
├── guardrails/            # pii.py, injection.py
├── audit/                 # log.py
└── cli.py                 # run, approvals, eval
config/policy.yaml         # see policy-spec.md
data/runbooks/             # synthetic runbooks (markdown)
data/tickets/              # synthetic tickets
evals/                     # datasets/, run_evals, thresholds, results/
tests/
.github/workflows/ci.yml   # lint → unit tests → eval gate (mock) ; nightly eval (real providers)
Makefile, .env.example, pyproject.toml
```

Later, beyond the MVP: `api/` (HTTP API + approval endpoints), `docker-compose.yml`, tracing.

`make` targets: `setup`, `ingest`, `demo`, `eval`, `test`, `lint`. `demo` and `eval` always use the mock; `demo-live` and `eval-live` use the real provider set in `.env` (later: `report`).
