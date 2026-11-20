---
id: RB-007
title: Access to a department shared folder
systems: [file-server, identity-provider]
tags: [access, file-share, group-membership, request]
owner: service-desk
last_reviewed: 2026-02-14
---

# Access to a department shared folder

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
A user asks for access to a department share such as the finance share. Typical wording: "can't open the finance folder", "access denied on the share", "adgang til fællesmappe".

## Symptoms
- Windows shows "Access is denied" on `\\fs-01\finance`
- The user recently joined or moved to the department

## Checks (read-only)
1. Read the ticket for the department and the data owner's approval *(tool: `get_ticket`, risk: read)*
2. If the ticket mentions no approval at all, stop here and hand the ticket back with a note asking the requester for the data owner's approval. This is a hand-back, not an escalation.
3. If the ticket says the data owner approved, propose the fix.

## Fix
1. Add the user to the share's group, e.g. `finance-share` *(tool: `add_user_to_group`, risk: high: always an approval request)*

## Verify
The user opens the share and can read files.

## Escalate when
- The share holds HR or legal data → that team's queue

## Notes
The approver checks that the data owner approved in the ticket itself.
