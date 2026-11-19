# ADR-0007: The assistant works for analysts, not requesters

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapters:** [Ch. 0 Introduction](../00-introduction.md) · [Ch. 6 Human-in-the-loop](../06-human-in-the-loop.md)

## Context
"Answers using internal runbooks" doesn't say who reads the answer. Runbooks are written for the service desk. An end user can't act on "clear temp files on app-prod-01", and alerts from monitoring have no human requester at all. Anything shown to a requester is also a channel for leaked data (threat T4) and for social engineering.

## Options considered
1. **The requester.** The assistant answers the person who raised the ticket directly. Analysts only see what it escalates.
2. **Analysts.** The assistant's normal output is an **internal note** for the service desk. A **public reply** to the requester is a separate, gated write.
3. **Both equally.** Every ticket gets a public reply and an internal note.

## Decision
Option 2. The internal note summarises the triage, cites runbooks and lists proposed actions. Posting a public reply is a proposed action (`post_ticket_comment` with public visibility). In the MVP it **always needs an approval request**. Allowing it automatically for self-service categories is a later config change, not a code change.

## Consequences

Benefits:
- The assistant writes in the analysts' language and can cite internal runbooks freely.
- Monitoring tickets and end-user tickets follow the same flow.
- Nothing reaches a requester without a human seeing it first, which keeps the T4 and T6 risk low in the MVP.

Costs and trade-offs:
- No ticket deflection in the MVP. Every requester-facing message costs an analyst a click.

Revisit once evaluation shows approvers rarely change public replies for a given category.
