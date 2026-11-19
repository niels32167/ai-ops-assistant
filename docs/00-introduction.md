# Chapter 0: Introduction

This chapter covers what this guide builds, who it is for, and how to get the most out of it.

[Guide index](../README.md#the-guide) · Next: [Choosing the right use cases](01-use-case-selection.md)

---

## The problem
IT operations teams spend a large share of their time on repetitive work: password and MFA resets, access requests, "disk full" alerts, onboarding checklists. The work is well understood and often documented in runbooks, but documentation alone doesn't do the work.

Large language models can now read a ticket, find the right runbook and carry out simple steps. The hard part is not getting a demo to work; it is making it **reliable, safe, auditable and measurable** enough to trust with real systems.

## What we build
An **AI Ops Assistant** that:

1. **Triages** incoming tickets (category, priority, triage confidence).
2. **Writes internal notes** for the service desk's analysts, based on internal runbooks, and cites them.
3. **Proposes actions**, one at a time, through a catalogue of tools (check disk, restart service, reset MFA …).
4. **Lets two deterministic gates decide** which tickets may be automated at all, and which actions run on their own, need an approver, or are denied.
5. **Hands the ticket back** to an analyst or **escalates** it. It never closes tickets.
6. **Logs everything** and is **evaluated continuously** against a labelled dataset.

<!-- TODO: screenshot of the approval queue or CLI output -->

The assistant works **for the service desk team**, not for the person who raised the ticket ([ADR-0007](adr/0007-assistant-works-for-analysts.md)). The words used throughout (escalation, approval request, hand-back …) are defined in the [glossary](../../CONTEXT.md).

## Who this is for
- **Engineers** who want a practical blueprint for production-minded AI automation.
- **IT / operations leads** evaluating where AI fits in their team.
- **Security and compliance teams** who need to assess AI automation before it touches production systems.

## How to read this guide
| If you have… | Read |
|---|---|
| 5 minutes | README → [Ch. 2 Architecture](02-architecture.md) → [Ch. 11 Results](11-results-and-lessons.md) |
| 30 minutes | Chapters 1, 2, 5, 6, 7 |
| An afternoon | Everything, and run `make demo` / `make eval` along the way |

## Scope and non-goals
- Simulated infrastructure, so anyone can run it safely.
- Provider-agnostic: a mock plus Anthropic and Azure OpenAI ([ADR-0001](adr/0001-provider-agnostic-llm-layer.md)).
- Not a production product. No real credentials or real systems.
- No model training or fine-tuning (see [ADR-0002](adr/0002-rag-over-fine-tuning.md)).

## Conventions
- Major decisions link to an [ADR](adr/).
- All data is synthetic.
