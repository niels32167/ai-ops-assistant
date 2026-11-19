---
id: RB-003
title: Account locked out after too many failed sign-ins
systems: [identity-provider, active-directory]
tags: [access, lockout, sign-in, password]
owner: service-desk
last_reviewed: 2026-02-03
---

# Account locked out after too many failed sign-ins

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
The user's account is locked after repeated failed sign-ins. Typical wording: "account locked", "too many attempts", "konto spærret".

## Symptoms
- Error: `ACCOUNT_LOCKED` or "Your account has been locked"
- The user may have changed their password recently and an old device keeps retrying

## Checks (read-only)
1. Read the ticket for the device and time of the lockout *(tool: `get_ticket`, risk: read)*
2. Confirm the user's identity through an approved channel before anything else. *(Human step.)*

## Fix
1. Locked accounts unlock automatically after 30 minutes. Tell the requester this in a public reply *(tool: `post_ticket_comment` with `visibility: public`, risk: low: always an approval request)*
2. If the lockout repeats, ask the user to remove the old password from phones and mail clients (no tool, human step)

## Verify
The user signs in successfully and no new lockout appears within an hour.

## Escalate when
- Lockouts come from unknown countries or IPs → security queue
- The account belongs to an administrator → security queue
- More than five accounts are locked at the same time → security queue (possible password spraying)

## Notes
If the user also lost their MFA device, use RB-001 after the account is unlocked.
