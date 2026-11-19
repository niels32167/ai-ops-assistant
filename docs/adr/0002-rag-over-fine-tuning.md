# ADR-0002: Use retrieval (RAG) instead of fine-tuning

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 3 Knowledge layer](../03-knowledge-layer.md)

## Context
The assistant needs organisation-specific knowledge: runbooks, system names, escalation contacts. This knowledge changes often. Every internal note has to cite the runbook it relied on, so analysts and approvers can check it and the audit log can trace it.

## Options considered
1. **Fine-tune a model** on runbooks and historical tickets.
2. **Retrieval-Augmented Generation (RAG):** search the runbooks when a ticket arrives and give the relevant sections to the model.
3. **Put every runbook in the prompt** (long context). This only works for very small runbook sets.

## Decision
Option 2. The search approach itself is in [ADR-0008](0008-hybrid-retrieval-local-embeddings.md).

## Consequences

Benefits:
- Updating knowledge means editing a runbook, not running a training job.
- Every internal note can cite the runbook section it used.
- Works with any provider, and no organisational data is sent anywhere for training.

Costs and trade-offs:
- Answer quality depends on retrieval quality, so retrieval is evaluated on its own (recall@3).
- Runbooks must be written with discipline: the template, metadata, an owner and a last-reviewed date.

Revisit if the model needs to learn a style or format that prompting cannot achieve.
