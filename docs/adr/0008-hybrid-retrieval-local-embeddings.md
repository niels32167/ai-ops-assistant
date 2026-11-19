# ADR-0008: Hybrid retrieval (keyword + vector) from the start, with a local embedding model

- **Status:** Proposed
- **Date:** 2026-11-19
- **Related chapter:** [Ch. 3 Knowledge layer](../03-knowledge-layer.md)

## Context
Tickets mix two kinds of query. One is exact identifiers: host names, error codes such as `DISK_USAGE_HIGH`, service names. The other is symptoms in the requester's own words, sometimes not in English ("min telefon er ny og jeg kan ikke logge ind"). The MVP has only 8–15 runbooks, which tempts us to start with keyword search alone. But `make demo` has to run fully offline with no API key.

## Options considered
1. **Keyword search (BM25) first,** adding vector search only if recall@3 misses its threshold.
2. **Hybrid search from the start,** with embeddings from the LLM provider's API (keyword-only in offline mock mode).
3. **Hybrid search from the start,** with a **small local embedding model** downloaded once at `make setup`.
4. **Long context, no search.** Put every runbook in the prompt.

## Decision
Option 3. Keyword search covers exact identifiers. Vector search covers paraphrased and non-English symptoms, which a keyword index alone misses no matter how few runbooks there are. A local model keeps the demo offline, free and deterministic, and gives the mock path the same retrieval behaviour as the real-provider path. The index is local (e.g. SQLite or Chroma). Provider embeddings can be added later as another adapter behind the same interface.

## Consequences

Benefits:
- One retrieval path for mock and real providers, so eval results are comparable.
- Multilingual and paraphrased tickets have a fair chance in recall@3.

Costs and trade-offs:
- Adds an embedding model dependency (download size, CPU time at ingest) and a vector index to an otherwise small project.
- Two scores to fuse means one more parameter to tune and explain.

Revisit if evaluation shows keyword-only matches hybrid on recall@3 across all slices. Then the simpler option wins.
