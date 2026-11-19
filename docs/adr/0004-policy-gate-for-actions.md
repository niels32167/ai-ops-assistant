# ADR-0004: Two deterministic gates: a ticket gate and an action gate, capped by the mode

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapters:** [Ch. 5 Tools](../05-tools-and-actions.md) · [Ch. 6 Human-in-the-loop](../06-human-in-the-loop.md) · [Ch. 10 Rollout](../10-deployment-and-rollout.md)

## Context
The model reads untrusted text (tickets, runbooks) and can be wrong or manipulated through prompt injection. Yet it has to trigger actions for the project to save any time. The first draft had one ordered rule list, checked per action, and that list mixed two different kinds of question:
- **Ticket questions:** should this ticket be automated at all? These depend on guardrail flags, category, `needs_human` and mode.
- **Action questions:** may this tool call run on its own? These depend on tool risk, target and environment.

The draft also used triage confidence to gate actions, even though it measures how sure the model is about the ticket's *category*, not whether a particular fix is right.

## Options considered
1. **Trust the model.** Tell it in the prompt when to ask for approval.
2. **A human approves everything.** Safe, but removes most of the value.
3. **One deterministic rule list, checked per action**, with ticket-level conditions repeated on every action.
4. **Two deterministic gates,** a ticket gate and an action gate, with the mode as an upper limit on both.

## Decision
Option 4. All rules live in version-controlled config ([policy spec](../reference/policy-spec.md)). Every decision records the rule that fired.

**Ticket gate.** Runs once, right after triage. It escalates the ticket when any of these hold:
- guardrails flagged injection or a secret in the ticket
- the category is a never-automate category (`security`, `hr`, `legal`)
- triage set `needs_human`
- triage confidence is below a threshold calibrated from evaluation data

Only tickets that pass go on to the Resolution step.

**Action gate.** Runs on *every* proposed action, including read tools and comments posted on tickets. It uses only the tool's risk level, the target (allow-lists and deny-lists) and the target's environment, never confidence. Each action is **allowed**, turned into an **approval request**, or **denied**. Unmatched actions default to an approval request. Every write action is dry-run before this gate.

**Mode as a ceiling.** Rules can never allow more than the mode does:
- **Shadow:** read tools run, nothing is written to tickets, and the output goes only to the audit log.
- **Suggest:** read tools run, and every write becomes an approval request.
- **Act:** the rules apply as written.

**Approvals:**
- An approver must have the approver role and must not be the requester.
- An edited action is a new proposed action and goes through the action gate again.
- No approval overrides a deny-listed target.
- An unanswered approval request escalates the ticket.

## Consequences

Benefits:
- A prompt injection can at most produce a proposal. It can never cause an unapproved high-risk action.
- "Must escalate" becomes a clean, measurable outcome at ticket level ([ADR-0006](0006-evaluation-in-ci.md)).
- Action decisions are fully deterministic and easy to explain: the same tool, target and mode always give the same answer.
- Autonomy grows by changing config (mode, rules, thresholds), backed by evaluation data. Setting the mode to shadow is the kill switch.

Costs and trade-offs:
- Gating read tools adds rules to maintain, but it stops lookups such as reading another user's ticket.
- The action gate cannot tell a confident fix from a guess. That job falls to the ticket gate and to approvers.

Revisit the thresholds (not the structure) whenever calibration data changes. Revisit per-action confidence only if evaluation shows tool-selection errors the risk rules can't catch.
