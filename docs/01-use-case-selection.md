# Chapter 1: Choosing the right use cases

This chapter covers how to decide *what* to automate with AI before deciding *how*.

Previous: [Introduction](00-introduction.md) · [Guide index](../README.md#the-guide) · Next: [Architecture](02-architecture.md)

---

## Why this matters
Most failed AI projects pick the wrong problem: too rare to pay off, too risky to automate, or not actually needing an LLM. Picking well is half the design.

## Key concepts
- **Volume × repeatability × risk.** Good candidates are frequent, follow a known procedure, and are cheap to get wrong (or easy to undo).
- **Not everything needs an LLM.** A rule or a script is cheaper, faster and more predictable when the input is already structured.
- **Workflow vs. agent.** A *workflow* runs LLM steps along a fixed code path; an *agent* decides its own steps. Start with workflows.

```mermaid
quadrantChart
    title Automation candidates
    x-axis Low volume --> High volume
    y-axis High risk --> Low risk
    quadrant-1 Automate first
    quadrant-2 Automate later
    quadrant-3 Leave to humans
    quadrant-4 Assist, don't act
    Password/MFA reset: [0.85, 0.55]
    Ticket triage: [0.9, 0.85]
    Disk-full alert: [0.7, 0.7]
    Firewall change: [0.25, 0.15]
    Onboarding checklist: [0.5, 0.6]
    Prod DB restore: [0.1, 0.05]
```
<!-- The positions are illustrative. Replace with your own estimates or real ticket data. -->

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| First use case | Chatbot · triage · auto-remediation | **Triage + runbook answers** | High volume, low risk, easy to measure |
| Autonomy level | Full agent · fixed workflow · hybrid | **Fixed workflow with one bounded Resolution step** | Predictable, testable ([ADR-0003](adr/0003-workflow-first-agent-later.md)) |

## Build it
1. Write down 10–20 candidate tasks (use the table in [`docs/reference/use-case-scoring.md`](reference/use-case-scoring.md)).
2. Score each one on volume, repeatability, risk, reversibility and how easy it is to measure.
3. Pick 2–3 for the MVP; record the rest as roadmap items.

## Checklist
- [ ] Every chosen use case has a measurable success metric.
- [ ] Every chosen use case has a defined "what if it's wrong?" answer.
- [ ] You can explain why an LLM is needed (vs. a script).

## Further reading
- Anthropic: [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) (workflows vs. agents)
