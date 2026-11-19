# Chapter 6: Human-in-the-loop & escalation

This chapter covers how to decide, in code, when the AI acts alone and when a person takes over.

Previous: [Tools & actions](05-tools-and-actions.md) · [Guide index](../README.md#the-guide) · Next: [Evaluation](07-evaluation.md)

---

## Why this matters
"Human-in-the-loop" is only useful if it is specific: *which* cases, *which* human, with *what* information, within *what* time.

## Three ways a human gets involved
| Term | Scope | What happens to the ticket |
|---|---|---|
| **Escalation** | The whole ticket | Goes to a named queue; the assistant stops working on it |
| **Approval request** | One proposed action | Paused until an approver decides; times out → escalation |
| **Denial** | One proposed action | Refused by policy; the assistant may try something else or escalate |

The normal ending is a **hand-back**: the ticket returns to the analysts with an internal note saying what was done. The assistant never closes tickets. Definitions: [glossary](../../CONTEXT.md).

## Two gates
```mermaid
flowchart TD
    T[Triaged ticket] --> A{Guardrail flags?<br/>injection, secret}
    A -->|yes| E1[Escalation: security queue]
    A -->|no| B{Never-automate category?<br/>security, hr, legal}
    B -->|yes| E2[Escalation: that category's queue]
    B -->|no| C{needs_human, or<br/>triage confidence < threshold?}
    C -->|yes| E3[Escalation: service desk queue]
    C -->|no| R[Resolution step]

    R --> P[Proposed action] --> D{Deny-listed target?}
    D -->|yes| X[Denial]
    D -->|no| F{Tool risk level}
    F -->|read / low| OK[Allowed]
    F -->|medium| G{Target env = prod?}
    G -->|no| OK
    G -->|yes| AR[Approval request]
    F -->|high| AR
    OK --> M{Mode ceiling}
    M -->|act| RUN[Run]
    M -->|suggest, write| AR
    M -->|shadow, write| LOG[Record only]
```
The ticket gate (top) uses triage confidence. The action gate (bottom) never does: the same tool, target and mode always get the same answer. Public replies always need an approval request. The rules are config, not code: [`config/policy.yaml`](reference/policy-spec.md).

## Designing the approval request
A good approval request lets an approver decide in **under 30 seconds**. It shows:
- the ticket summary (redacted)
- the proposed action and its **dry-run output**
- the model's reason and the **runbook section it relied on**
- the tool's risk level, the triage confidence, and the rule that fired
- one-key approve / reject (with a reason) / edit in the CLI

<!-- TODO: screenshot of the CLI approval queue -->

## Who may approve
- Only analysts with the **approver** role, and never the requester of the same ticket. This blocks the "ask for your own admin rights" attack.
- An **edit** creates a new proposed action that goes through the action gate again, so editing `vpn-users` into `admins` ends in a denial.
- A **rejection** goes back to the model with its reason.
- An approval request nobody answers within the timeout becomes an **escalation**.

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Gate structure | One rule list per action · ticket gate + action gate | **Two gates** | Ticket-level questions are answered once; must-escalate becomes measurable ([ADR-0004](adr/0004-policy-gate-for-actions.md)) |
| Where rules live | Prompt · code · config | **Config (YAML)** | Auditable, changeable without deploy |
| Confidence | Gate actions on it · gate tickets on it | **Ticket gate only, calibrated from eval data** (Ch. 7) | It measures triage certainty, not whether a fix is right |
| Feedback | None · thumbs · structured | **Structured reject reasons** | Feeds the improvement loop (Ch. 9) |
| Approval interface | CLI · HTTP API · chat tool · ticket system | **CLI in the MVP** | Simple to build and to record for the demo; API later |

## Checklist
- [ ] Every never-automate category is explicit
- [ ] Approval requests include the evidence, not just the action
- [ ] Rejections are captured with a reason
- [ ] Unanswered approval requests time out into an escalation
- [ ] A requester can never approve their own action
