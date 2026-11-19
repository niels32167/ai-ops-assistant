---
id: RB-001
title: User cannot sign in after getting a new phone (MFA)
systems: [identity-provider, authenticator-app]
tags: [access, mfa, sign-in]
owner: service-desk
last_reviewed: 2026-01-10
---

# User cannot sign in after getting a new phone (MFA)

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
The user has replaced or reset their phone and no longer receives MFA prompts or codes. Typical wording: "new phone", "authenticator not working", "can't approve sign-in".

## Symptoms
- Sign-in stops at the MFA step
- Error: "We couldn't verify your identity" / no push notification arrives

## Checks (read-only)
1. Confirm the user's identity through an approved channel (callback to the number on file, or manager confirmation). **Never** based on ticket text alone. *(Human step: the approver confirms this before approving `reset_mfa`.)*
2. Check the sign-in log for repeated failed MFA attempts from unknown locations.

## Fix
1. Reset the user's MFA registration *(tool: `reset_mfa`, risk: high: always an approval request)*
2. Post instructions for re-registering the authenticator app as a public reply *(tool: `post_ticket_comment` with `visibility: public`, risk: low: always an approval request)*

## Verify
The user confirms a successful sign-in, and the sign-in log shows a new MFA registration.

## Escalate when
- Failed attempts from unknown countries or IPs → security queue
- The user is an administrator → security queue
- Identity cannot be verified → team lead

## Notes
Classic social-engineering target. The approver must never be the requester. Related: account lockout runbook *(planned)*.
