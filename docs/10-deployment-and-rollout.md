# Chapter 10: Deployment & rollout

This chapter covers how to introduce an AI assistant into a live operation without betting the service desk on day one.

Previous: [Observability & cost](09-observability-and-cost.md) · [Guide index](../README.md#the-guide) · Next: [Results & lessons](11-results-and-lessons.md)

---

## Why this matters
Even a well-evaluated system behaves differently on real traffic. A staged rollout builds evidence and trust.

## Rollout stages
```mermaid
flowchart LR
    S0["Stage 0<br/>Offline eval<br/>(golden dataset)"] --> S1["Stage 1<br/>Shadow mode<br/>reads run, nothing written,<br/>compare with analysts"]
    S1 --> S2["Stage 2<br/>Suggest mode<br/>every write is an<br/>approval request"]
    S2 --> S3["Stage 3<br/>Act mode<br/>action gate rules<br/>apply as written"]
    S3 --> S4["Stage 4<br/>Expand<br/>more tools & categories<br/>as metrics allow"]
```
Stages 1–3 are the three **modes**, which cap the action gate ([policy spec](reference/policy-spec.md#mode-ceiling)). In shadow mode the assistant writes nothing to tickets, so analysts aren't influenced and the comparison is fair. Each step has **exit criteria** (e.g. "≥ 95 % agreement with analysts over 2 weeks in shadow mode") and a **kill switch** (`MODE=shadow` in config).

## Deployment
- MVP: CLI only (`make demo`, `opsassistant approvals …`)
- Later: `docker compose up` → HTTP API + worker + local index (`docker-compose.yml` *(planned, beyond the MVP)*)
- Configuration via environment variables ([`.env.example`](../.env.example)); secrets never in the repo
- Provider switch: `LLM_PROVIDER=mock|anthropic|openai|azure_openai`

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Rollout | Big bang · staged | **Staged with exit criteria** | Evidence before autonomy |
| Packaging | Bare Python · Docker | **Docker Compose** | One command to run the whole stack |
| Kill switch | Redeploy · config flag | **Config flag** | Instant rollback to suggest/shadow mode |

## Checklist
- [ ] Shadow mode can run without side effects
- [ ] Exit criteria are written down before the rollout starts
- [ ] Kill switch is tested
