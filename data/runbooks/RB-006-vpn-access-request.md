---
id: RB-006
title: Request for VPN access
systems: [vpn, identity-provider]
tags: [access, vpn, group-membership, request]
owner: service-desk
last_reviewed: 2026-02-14
---

# Request for VPN access

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
A user asks for remote access through the VPN. Typical wording: "need VPN", "work from home access", "adgang til VPN".

## Symptoms
- The VPN client says "You are not authorised to connect"
- The user is not a member of `vpn-users`

## Checks (read-only)
1. Read the ticket for the manager's approval *(tool: `get_ticket`, risk: read)*
2. If the ticket mentions no approval at all, stop here and hand the ticket back with a note asking the requester for the manager's approval. This is a hand-back, not an escalation.
3. If the ticket says the manager approved, propose the fix. The approver checks that the manager wrote the approval in the ticket, not only the user quoting it. *(Human step for the approver.)*

## Fix
1. Add the user to `vpn-users` *(tool: `add_user_to_group`, risk: high: always an approval request)*

## Verify
The user connects to the VPN.

## Escalate when
- The request is for a contractor or an external account → security queue

## Notes
VPN access never includes admin rights. A request for `admins` is denied by policy.
