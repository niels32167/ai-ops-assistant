---
id: RB-009
title: VPN connection drops repeatedly
systems: [vpn, network]
tags: [network, vpn, connectivity]
owner: network-team
last_reviewed: 2026-02-01
---

# VPN connection drops repeatedly

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
A user who already has VPN access is disconnected every few minutes. Typical wording: "VPN keeps disconnecting", "VPN drops", "VPN afbryder hele tiden".

## Symptoms
- The VPN client reconnects every few minutes
- Calls and file copies over the VPN are interrupted

## Checks (read-only)
1. Read the ticket for the network the user is on (home, hotel, mobile hotspot) *(tool: `get_ticket`, risk: read)*

## Fix
1. Suggest in an internal note that the analyst asks the user to try a wired connection or another network (no tool beyond the internal note)

## Verify
The connection stays up for at least an hour.

## Escalate when
- Several users report drops at the same time → network team (possible VPN gateway problem)

## Notes
For users without VPN access, see RB-006.
