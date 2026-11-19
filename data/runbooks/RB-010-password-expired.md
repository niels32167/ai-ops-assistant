---
id: RB-010
title: Password expired or forgotten
systems: [identity-provider, self-service-portal]
tags: [access, password, sign-in, self-service]
owner: service-desk
last_reviewed: 2026-02-03
---

# Password expired or forgotten

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
The user's password has expired or they forgot it. Typical wording: "password expired", "forgot my password", "glemt mit kodeord".

## Symptoms
- Error: `PASSWORD_EXPIRED` at sign-in
- The user cannot remember their password

## Checks (read-only)
1. Read the ticket to confirm it is about a password, not a lockout (RB-003) or MFA (RB-001) *(tool: `get_ticket`, risk: read)*

## Fix
1. Point the requester to the self-service password reset portal in a public reply *(tool: `post_ticket_comment` with `visibility: public`, risk: low: always an approval request)*

## Verify
The user signs in with the new password.

## Escalate when
- The user has no registered self-service method → service desk analyst
- The user pasted their password in the ticket → security queue (handled by the guardrails)

## Notes
The service desk never sets or reads a user's password.
