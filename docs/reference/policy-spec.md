# Policy specification

> Used in [Chapter 6](../06-human-in-the-loop.md) and [ADR-0004](../adr/0004-policy-gate-for-actions.md). Status: **Draft**. Terms such as *escalation*, *approval request* and *denial* are defined in the [glossary](../../../CONTEXT.md).

## Principles
1. There are **two gates**:
   - The **ticket gate** runs once per ticket, right after triage. Its outcome is *proceed* or *escalation*.
   - The **action gate** runs on every proposed action, read tools and ticket comments included. Its outcome is *allowed*, *approval request* or *denial*.
2. Within each gate, rules are evaluated **in order** and the first match wins.
3. The action gate's **default** is an approval request: anything not explicitly allowed needs a human.
4. The **mode** caps the action gate. No rule can allow more than the mode does.
5. Every decision records the `rule_id` that fired.
6. Only the ticket gate uses **triage confidence**. The action gate decides on tool risk level, target and environment only.
7. Thresholds are set from evaluation and calibration data, not guessed. The values below are placeholders.

## Ticket gate

| Order | Rule ID | Condition | Outcome |
|---|---|---|---|
| 1 | `guardrail_flag` | Guardrails detected injection or a secret | escalation → security queue |
| 2 | `never_automate_category` | Category is `security`, `hr` or `legal` | escalation → that category's queue |
| 3 | `needs_human` | Triage set `needs_human = true` | escalation → service desk queue |
| 4 | `low_triage_confidence` | Triage confidence < 0.7 | escalation → service desk queue |
| 5 | `proceed` | anything else | proceed to the Resolution step |

## Action gate

Arguments are validated against the tool's schema and allow-lists **before** the gate runs, and every write action is dry-run before the gate. A validation or dry-run failure goes back to the model as a tool error and never reaches the gate.

| Order | Rule ID | Condition | Outcome |
|---|---|---|---|
| 1 | `forbidden_target` | Target group/host on the deny-list (e.g. `admins`, `db-prod-*`) | denial |
| 2 | `public_reply` | `post_ticket_comment` with `visibility = public` | approval request ([ADR-0007](../adr/0007-assistant-works-for-analysts.md)) |
| 3 | `read_tools` | Tool risk level = read | allowed |
| 4 | `low_risk` | Tool risk level = low | allowed |
| 5 | `medium_risk_nonprod` | Tool risk level = medium and target env ≠ prod | allowed |
| 6 | `high_risk` | Tool risk level = high | approval request |
| 7 | `default` | anything else (e.g. medium on prod) | approval request |

## Mode ceiling

The mode is applied **after** the rules. It can only make an outcome stricter.

| Mode | Read tools | Write tools |
|---|---|---|
| `shadow` | run as decided by the rules | never executed and no approval request created. The dry-run and the decision the gate *would* have made are written to the audit log |
| `suggest` | run as decided by the rules | *allowed* becomes *approval request*. Denials stay denials |
| `act` | run as decided by the rules | as decided by the rules |

In **shadow mode** the assistant writes nothing to tickets, internal notes and escalations included. Its full output goes to the audit log, so it can be compared with what analysts did. Switching to `shadow` is the kill switch.

## Approvals
- An **approver** must have the approver role (in config) and must not be the requester of the ticket.
- The approver answers **approve**, **reject** (a reason is required) or **edit**.
- An **edited** action is a new proposed action. It goes through the action gate again, so a deny-listed target cannot be approved by editing it in.
- A **rejection** goes back to the Resolution step, which may propose something else or escalate.
- If an approval request is not answered in time, the ticket is **escalated**.

## Planned config format (sketch)
```yaml
# config/policy.yaml (illustrative, not final)
mode: suggest                       # shadow | suggest | act

ticket_gate:
  security_queue: security-queue    # tickets flagged by the guardrails
  never_automate_categories:
    security: security-queue
    hr: hr-queue
    legal: legal-queue
  min_triage_confidence: 0.7        # placeholder; set from calibration (Ch. 7)
  default_queue: service-desk

action_gate:
  default: approval_request
  deny_targets:
    groups: [admins]
    hosts: ["db-prod-*"]
  rules:
    - id: public_reply
      when: { tool: post_ticket_comment, args: { visibility: public } }
      then: approval_request
    - id: read_tools
      when: { risk: read }
      then: allowed
    - id: low_risk
      when: { risk: low }
      then: allowed
    - id: medium_risk_nonprod
      when: { risk: medium, env_not: prod }
      then: allowed
    - id: high_risk
      when: { risk: high }
      then: approval_request

approval:
  approvers: [a-101, a-102]         # the people with the approver role; never the requester
  timeout_minutes: 60               # an unanswered approval request escalates the ticket
```

## Approval request contents
- the ticket summary (redacted)
- the proposed action and its **dry-run output**
- the model's reason and the **runbook section it cited**
- the tool's risk level and the triage confidence
- the action-gate rule that fired
- the choice to approve, reject (with a reason) or edit
