"""Hybrid retrieval (ADR-0008): BM25 for exact identifiers, embeddings for paraphrased
and non-English symptoms.

BM25 is squashed into 0..1 with ``bm25 / (bm25 + BM25_HALF)``, so a keyword score
means the same thing for every query. A chunk is relevant when either signal is strong
on its own: a Danish ticket shares no words with an English runbook, and an error code
can match exactly while meaning little to the embedding model. Relevant chunks are
ranked by a weighted sum of both scores.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

from opsassistant.knowledge.bm25 import BM25
from opsassistant.knowledge.embeddings import Embedder
from opsassistant.knowledge.index import KnowledgeIndex, index_text
from opsassistant.models import RunbookChunk, StrictModel

VECTOR_WEIGHT = 0.6
BM25_HALF = 6.0
"""The BM25 score that counts as a half-strength keyword match."""
MIN_SIMILARITY = 0.40
MIN_KEYWORD = 0.45
"""Relevance thresholds. Placeholders until the evaluation suite measures recall@3."""


class ScoredChunk(StrictModel):
    chunk: RunbookChunk
    score: float
    similarity: float
    keyword: float


class KnowledgeBase(Protocol):
    def search(
        self,
        query: str,
        k: int = 3,
        systems: Sequence[str] | None = None,
        tags: Sequence[str] | None = None,
    ) -> list[ScoredChunk]:
        """The k most relevant chunks, best first. Empty when nothing is relevant."""
        ...

    def runbook_sections(self, runbook_id: str) -> list[RunbookChunk]:
        """Every section of a runbook, in the order of its file. Empty if there is none."""
        ...


_RUNBOOK_ID = re.compile(r"\bRB-\d{3}\b")


def runbook_ids_in(text: str) -> list[str]:
    """The runbook IDs a text names, such as "RB-002", in order and without repeats."""
    return list(dict.fromkeys(_RUNBOOK_ID.findall(text)))


def whole_runbooks(
    knowledge: KnowledgeBase, hits: Sequence[ScoredChunk], named: Sequence[str] = ()
) -> list[RunbookChunk]:
    """Every section of each runbook the hits come from, best hit's runbook first.

    A hit is often a runbook's "when to use" or "symptoms" section; the model needs the
    checks, the fix and the escalation criteria of the same runbook to follow it.
    Runbooks named by ID come before the hits; an ID with no runbook adds nothing.
    """
    runbook_ids = dict.fromkeys([*named, *(hit.chunk.runbook_id for hit in hits)])
    return [chunk for runbook_id in runbook_ids for chunk in knowledge.runbook_sections(runbook_id)]


def matches_filters(
    chunk: RunbookChunk, systems: Sequence[str] | None, tags: Sequence[str] | None
) -> bool:
    if systems and not set(systems) & set(chunk.systems):
        return False
    return not (tags and not set(tags) & set(chunk.tags))


class Retriever:
    def __init__(self, index: KnowledgeIndex, embedder: Embedder) -> None:
        if index.model != embedder.name:
            raise ValueError(
                f"the index was built with {index.model}, not {embedder.name}; re-run ingestion"
            )
        self._index = index
        self._embedder = embedder
        self._bm25 = BM25([index_text(chunk) for chunk in index.chunks])

    def search(
        self,
        query: str,
        k: int = 3,
        systems: Sequence[str] | None = None,
        tags: Sequence[str] | None = None,
    ) -> list[ScoredChunk]:
        similarities = self._index.vectors @ self._embedder.embed([query])[0]
        keyword_scores = self._bm25.scores(query)
        hits = []
        for chunk, similarity, bm25 in zip(
            self._index.chunks, similarities, keyword_scores, strict=True
        ):
            if not matches_filters(chunk, systems, tags):
                continue
            keyword = bm25 / (bm25 + BM25_HALF)
            score = VECTOR_WEIGHT * float(similarity) + (1 - VECTOR_WEIGHT) * keyword
            if similarity >= MIN_SIMILARITY or keyword >= MIN_KEYWORD:
                hits.append(
                    ScoredChunk(
                        chunk=chunk,
                        score=round(score, 4),
                        similarity=round(float(similarity), 4),
                        keyword=round(keyword, 4),
                    )
                )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:k]

    def runbook_sections(self, runbook_id: str) -> list[RunbookChunk]:
        # Ingestion keeps each runbook's sections in file order, and the index keeps them.
        return [chunk for chunk in self._index.chunks if chunk.runbook_id == runbook_id]
