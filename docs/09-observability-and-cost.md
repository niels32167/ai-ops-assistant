# Chapter 9: Observability & cost

This chapter covers how to see what the assistant is doing, what it costs, and how it improves over time.

> Not built in the MVP: this chapter is design prose only. The MVP's audit log already holds the data these metrics need.

Previous: [Security & compliance](08-security-and-compliance.md) · [Guide index](../README.md#the-guide) · Next: [Deployment & rollout](10-deployment-and-rollout.md)

---

## Why this matters
Once running, the questions change from "does it work?" to "is it still working, is it worth it, and where does it fail?"

## Key concepts
- **Tracing:** one trace per ticket, with a span per step (guardrails, triage, ticket gate, retrieval, LLM call, action gate, tool).
- **Operational metrics:** volume, hand-back rate, escalation rate (per queue and rule), approval-request rate, approval vs. rejection rate, time to hand-back.
- **Quality signals:** rejections (with reasons), hand-backs that analysts had to redo, re-opened tickets.
- **Cost:** tokens and spend per ticket and per category; compare with the human time saved.

## The improvement loop
```mermaid
flowchart LR
    P[Production] --> T[Traces & audit log]
    T --> D[Dashboard]
    T --> F[Failures & rejections]
    F --> L[Label new cases]
    L --> E[(Golden dataset)]
    E --> C[Improve prompt / runbook / policy]
    C --> CI[Eval gate] --> P
```

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Tracing | Logs only · OpenTelemetry · LLM-specific platform | **OpenTelemetry-style spans to local storage** | Vendor-neutral; can export later |
| Dashboard | Grafana · notebook · static report | **Simple static report from the audit log** | Low setup; enough for a small team |

## Build it
1. Wrap each pipeline step in a span (`trace_id` = ticket ID)
2. Record tokens, latency and cost on every LLM call
3. `make report` → `docs/images/dashboard.png` + markdown summary

## Checklist
- [ ] You can answer "why did it do that?" for any ticket in under 2 minutes
- [ ] Cost per ticket is known per category
- [ ] Rejections flow back into the eval dataset
