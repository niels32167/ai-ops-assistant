# Appendix: Mapping the architecture to common platforms

This appendix shows the same design, expressed in tools many organisations already use.

Previous: [Results & lessons](11-results-and-lessons.md) · [Guide index](../README.md#the-guide)

---

The reference implementation in this repo is plain Python so it can be read, run and tested anywhere. In practice, many teams build the same thing on platforms they already license. The architecture does not change, only where each component lives.

| Component (this repo) | Microsoft-centric | Atlassian-centric | Other / open |
|---|---|---|---|
| Ticket intake | Teams / Outlook | Jira Service Management | Zendesk, ServiceNow, email |
| LLM | Azure OpenAI / Copilot | Atlassian AI features | Claude, OpenAI, local models |
| Knowledge base | SharePoint + Copilot Studio knowledge | Confluence | Markdown + vector index |
| Orchestrator | Copilot Studio / Power Automate | JSM automation rules | Python (this repo), n8n |
| Ticket gate + action gate | Power Automate conditions + approvals | Automation rules + approvals | `config/policy.yaml` |
| Tools | Microsoft Graph, Intune, Azure Automation runbooks | Webhooks, Forge apps | Scripts behind an API |
| Audit log | Purview / Log Analytics | Audit log + webhook to SIEM | Append-only JSONL / database |
| Evaluation | Copilot Studio test sets (if available) / custom | Custom | `evals/` (this repo) |

## What transfers, whatever the platform
- Use-case selection (Ch. 1)
- Ticket gate and action gate in front of automation (Ch. 5–6)
- Labelled evaluation set and regression checks (Ch. 7)
- Threat model and audit trail (Ch. 8)
- Staged rollout (Ch. 10)

<!-- TODO: verify current product names/features before publishing, since platform features change quickly. -->
