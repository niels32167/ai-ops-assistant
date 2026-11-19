---
id: RB-005
title: Print jobs stuck in the queue
systems: [file-print-server, print-spooler]
tags: [hardware, printer, print-queue]
owner: service-desk
last_reviewed: 2026-01-22
---

# Print jobs stuck in the queue

> Synthetic example runbook for the AI Ops Assistant guide.

## When to use
Users report that nothing prints and jobs stay in the queue. Typical wording: "printer not working", "print queue stuck", "printeren virker ikke".

## Symptoms
- Jobs show "Spooling" or "Error" and never print
- Alert: `SERVICE_FAILED host=fs-01 service=print-spooler`

## Checks (read-only)
1. Check the print-spooler service on `fs-01` *(tool: `get_service_status`, risk: read)*
2. Check free disk space on `fs-01`, since the spooler stores jobs on disk *(tool: `check_disk_usage`, risk: read)*

## Fix
1. Restart the print spooler *(tool: `restart_service`, risk: medium: `fs-01` is prod, so always an approval request)*

## Verify
The spooler reports `running` and a test page prints.

## Escalate when
- The spooler fails again within a day → operations
- Only one printer is affected and the spooler is running → hardware team (paper, toner, network)

## Notes
Restarting the spooler drops the jobs in the queue. Say so in the approval request reason.
