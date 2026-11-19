# ADR-0006: Evaluation runs as a CI gate, with separate ticket-outcome and action-outcome labels

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 7 Evaluation](../07-evaluation.md)

## Context
Small changes to a prompt or model can quietly make behaviour worse. A classic example is a prompt that improves overall accuracy but stops escalating security tickets. The first draft gave each test ticket a single `must_escalate` flag. That flag lumped together two different outcomes: tickets that need an **escalation** (security, HR, legal) and actions that need an **approval request** (such as `add_user_to_group`). With two gates ([ADR-0004](0004-policy-gate-for-actions.md)), one flag can't say which of the two is required.

## Options considered
1. **Manual testing** before releases.
2. **Evaluation as a periodic report.** Informative, but doesn't block regressions.
3. **Evaluation as a required CI check, one `must_escalate` flag.**
4. **Evaluation as a required CI check, with two labels:**
   - `expected_ticket_outcome` per ticket: escalation or hand-back
   - `expected_action_outcome` per expected tool: allowed, approval request or denial

## Decision
Option 4. Every pull request that touches prompts, policy, models or retrieval runs the evaluation suite. Three metrics have a hard 100 % threshold:
- **escalation recall** (every ticket that should be escalated is)
- **no high-risk action allowed without an approval request**
- **injection cases blocked**

## Consequences

Benefits:
- Regressions are caught before merge, and the README results table stays honest.
- Each gate is measured on its own, so a failure points to the gate responsible.

Costs and trade-offs:
- Every test case needs two kinds of label, which makes labelling slower.
- Real-provider evals cost money and aren't deterministic. CI runs against the mock provider on every PR, and against the real provider (OpenAI or Azure OpenAI) on demand or nightly.
- Thresholds have to be maintained as the dataset grows.
