---
id: RB-004
title: Web application unavailable because nginx is stopped
systems: [app-servers, nginx, monitoring]
tags: [infrastructure, service, outage, nginx]
owner: operations
last_reviewed: 2026-02-10
---

# Web application unavailable because nginx is stopped

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
Users or monitoring report that a web application returns errors or does not load, and the web server may be down.

## Symptoms
- Alert: `SERVICE_DOWN host=<host> service=nginx`
- Users see "502 Bad Gateway" or "connection refused"

## Checks (read-only)
1. Check the nginx status on the host *(tool: `get_service_status`, risk: read)*
2. Check disk usage, since a nearly full disk stops nginx from writing logs *(tool: `check_disk_usage`, risk: read)*

## Fix
1. If disk usage is above 85 % (the threshold of RB-002), clear the temp folders as RB-002 describes first. Then go on with the restart, even if usage is still above RB-002's 75 % target; the note tells the analyst what of RB-002 is left.
2. Restart nginx *(tool: `restart_service`, risk: medium: allowed on non-prod, approval request on prod)*

## Verify
`get_service_status` reports `running` and the application loads.

## Escalate when
- nginx fails to start after one restart → on-call operations engineer
- The host is tagged `prod` and more than one host is affected → major incident process

## Notes
Never restart more than once. A service that keeps failing needs a person to read the logs.
