---
id: RB-002
title: Disk space alert on an application server
systems: [app-servers, monitoring]
tags: [infrastructure, disk, alert]
owner: operations
last_reviewed: 2026-01-10
---

# Disk space alert on an application server

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
Monitoring raises "disk usage above 85 %" for an application server.

## Symptoms
- Alert: `DISK_USAGE_HIGH host=<host> volume=<vol> usage=<n>%`
- The application may log write errors

## Checks (read-only)
1. Check current usage per volume *(tool: `check_disk_usage`, risk: read)*
2. Identify the largest directories. The same check lists the allow-listed temp folders with their sizes, largest first; those are the usual suspects. Old log files are the other usual suspect; a person looks at them only if usage is still high after the temp folders are cleared (no tool, human step).

## Fix
1. Clear allow-listed temp folders *(tool: `clear_temp_files`, risk: medium: allowed on non-prod, approval request on prod)*
2. If logs are the cause, ask the application owner before deleting anything (no tool, human step)

## Verify
Usage is below 75 % and the alert clears within 15 minutes.

## Escalate when
- The host is tagged `prod` and usage is above 95 % → on-call operations engineer
- Growth is unexplained, e.g. more than 10 % in an hour → operations (possible runaway process)
- It is a database volume → database owner, never clean it automatically

## Notes
Recurring alerts on the same host point to a capacity problem. Create a follow-up task instead of repeating the cleanup.
