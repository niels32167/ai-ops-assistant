# Chapter 3: The knowledge layer

This chapter covers how to turn the IT team's know-how into knowledge an AI can find and use reliably.

Previous: [Architecture](02-architecture.md) · [Guide index](../README.md#the-guide) · Next: [Prompts & structured output](04-prompts-and-structured-output.md)

---

## Why this matters
The model's answers can only be as good as the knowledge it is given. In IT operations that knowledge is scattered across wikis, old tickets and people's heads. **Knowledge engineering is usually more work than prompt engineering, and pays off more.**

## Key concepts
- **Retrieval-Augmented Generation (RAG):** search for relevant documents at question time and include them in the prompt.
- **AI-ready runbooks:** consistent structure (symptoms → checks → fix → escalate when), metadata and one topic per section.
- **Chunking:** split documents into retrievable pieces. In this project we split by section (headings), not by fixed size.
- **Metadata filters:** system, tags, owner, last-reviewed date. Runbooks have no risk level: risk belongs to tools ([Ch. 5](05-tools-and-actions.md)).
- **Freshness:** stale runbooks are worse than none. Flag anything older than N months.

```mermaid
flowchart LR
    A[Raw docs<br/>wiki, tickets, notes] --> B[Normalise to<br/>runbook template]
    B --> C[Chunk by section<br/>+ metadata]
    C --> D[Embed + index]
    D --> E[(Vector / hybrid index)]
    Q[Ticket] --> R[Retriever<br/>hybrid search + filters]
    E --> R
    R --> P[Prompt context<br/>with source IDs]
```

## Decisions & trade-offs
| Decision | Options | Chosen | Why |
|---|---|---|---|
| Adapt the model | Fine-tune · RAG | **RAG** | Knowledge changes weekly; citations needed ([ADR-0002](adr/0002-rag-over-fine-tuning.md)) |
| Search | Keyword (BM25) · vector · hybrid | **Hybrid** | Error codes and host names need exact matches; paraphrased and non-English symptoms need semantic search ([ADR-0008](adr/0008-hybrid-retrieval-local-embeddings.md)) |
| Embeddings | Provider API · local model | **Small local model** | `make demo` stays offline; mock and real runs retrieve the same way |
| Index | Managed vector DB · local | **Local (e.g. SQLite / Chroma)** | Runs offline; swappable later |
| Chunking | Fixed tokens · by heading | **By heading** | Runbook sections are natural units |
| What the model sees | Matched sections · whole runbooks | **Every section of each runbook in the top 3** | The matching sections (symptoms, when to use) rarely hold the checks and fix the model must follow ([ADR-0010](adr/0010-search-sections-show-whole-runbooks.md)) |

## Build it
1. Define the runbook template → [`data/runbooks/_template.md`](../data/runbooks/_template.md)
2. Write 8–15 synthetic runbooks (see examples in [`data/runbooks/`](../data/runbooks/))
3. Ingestion: `knowledge/ingest.py` *(planned)*: parse, chunk, attach metadata, index
4. Retrieval: `knowledge/retriever.py` *(planned)*: hybrid search, top-k, return source IDs
5. Add retrieval tests: "for this ticket, the right runbook should be in the top 3"

## Try it
```bash
make ingest
python -m opsassistant.cli search "user cannot log in after phone replacement"
```

## Checklist
- [ ] Every chunk carries a source ID that ends up in the internal note
- [ ] Retrieval is evaluated separately from generation (recall@k)
- [ ] Runbooks have an owner and a last-reviewed date

## Further reading
- [Diátaxis](https://diataxis.fr/), a useful lens for structuring runbooks (how-to vs. reference)
