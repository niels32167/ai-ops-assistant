# Use-case scoring

> Used in [Chapter 1](../01-use-case-selection.md). Status: **Draft**. Scores are illustrative placeholders.

## Method
Score each candidate 1–5 on each criterion. Risk and reversibility are scored so that **higher = safer**.

| Criterion | Question | Weight |
|---|---|---|
| Volume | How often does this happen? | 3 |
| Repeatability | Is there a known, documented procedure? | 2 |
| Safety | How bad is a wrong action? (5 = harmless) | 3 |
| Reversibility | Can a mistake be undone easily? | 2 |
| Measurability | Can success be checked automatically? | 2 |
| Needs language understanding | Is an LLM actually needed (vs. a script)? | 1 |

`Score = Σ (score × weight)`, max 65.

## Candidates

| Use case | Vol | Rep | Safe | Rev | Meas | LLM | Score | Decision |
|---|---|---|---|---|---|---|---|---|
| Ticket triage (category, priority, routing) | 5 | 4 | 5 | 5 | 5 | 5 | 63 | MVP |
| Answer "how do I…" from runbooks | 5 | 4 | 4 | 5 | 4 | 5 | 58 | MVP |
| Disk-space alert → diagnose + clean temp | 3 | 5 | 4 | 3 | 4 | 2 | 47 | MVP (tool demo) |
| Restart a failed service (non-prod) | 3 | 4 | 3 | 4 | 4 | 2 | 44 | MVP (allowed on non-prod) |
| MFA reset | 4 | 5 | 2 | 3 | 4 | 2 | 44 | Approval request only |
| Access request → add to group | 4 | 3 | 2 | 4 | 3 | 3 | 41 | Approval request only |
| Onboarding checklist | 2 | 5 | 3 | 3 | 4 | 2 | 41 | Roadmap |
| Firewall rule change | 1 | 2 | 1 | 2 | 2 | 3 | 21 | Leave to humans |
| Production database restore | 1 | 3 | 1 | 1 | 2 | 1 | 19 | Leave to humans |

<!-- TODO: adjust scores; if possible base volume on real (anonymised) ticket statistics. -->
