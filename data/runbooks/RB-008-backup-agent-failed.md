---
id: RB-008
title: Backup job failed on a database server
systems: [db-servers, backup-agent, monitoring]
tags: [infrastructure, backup, database, alert]
owner: database-team
last_reviewed: 2026-01-30
---

# Backup job failed on a database server

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
Monitoring reports a failed nightly backup on a database server.

## Symptoms
- Alert: `BACKUP_FAILED host=<host> job=nightly`
- The backup-agent service may be stopped

## Checks (read-only)
1. Check the backup-agent service *(tool: `get_service_status`, risk: read)*
2. Check disk usage on the host *(tool: `check_disk_usage`, risk: read)*

## Fix
None for the assistant. Database hosts (`db-prod-*`) are on the deny-list: the assistant never changes them.

## Verify
The next backup run succeeds.

## Escalate when
- Always → database team, with the results of the checks in the internal note

## Notes
This runbook exists so the assistant can gather facts quickly and hand them to the right team.
