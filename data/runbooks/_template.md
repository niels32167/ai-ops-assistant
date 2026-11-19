---
id: RB-000
title: Short, specific title (symptom or task)
systems: [system-a, system-b]
tags: [category, keywords]
owner: team-or-role
last_reviewed: YYYY-MM-DD
---

# <Title>

## When to use
One or two sentences: the situation this runbook covers. Include typical user wording and error messages.

## Symptoms
- What the user or monitoring reports
- Exact error codes / messages (helps keyword search)

## Checks (read-only)
1. Check …
2. Check …

## Fix
1. Step … *(tool: `tool_name`, risk: low)*
2. Step …

## Verify
How to confirm the fix worked.

## Escalate when
- Condition → team/queue
- Condition → team/queue

## Notes
Known pitfalls, related runbooks (`RB-xxx`).

<!-- Writing rules: one topic per runbook; one action per step; name the tool and its risk level for every write step;
     always include "Escalate when" (conditions that hand the whole ticket to a queue).
     Runbooks have no risk level of their own: the action gate only uses the tool's risk level.
     This structure is what makes runbooks AI-ready (Ch. 3). -->
