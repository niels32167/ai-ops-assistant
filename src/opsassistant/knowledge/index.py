"""The local index: runbook chunks plus their embedding vectors, saved under .data/."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pydantic import TypeAdapter

from opsassistant.knowledge.embeddings import Embedder, Vectors
from opsassistant.models import RunbookChunk

_CHUNKS = TypeAdapter(list[RunbookChunk])


def index_text(chunk: RunbookChunk) -> str:
    """What gets indexed: the section in the context of its runbook."""
    return f"{chunk.title}\n{chunk.section}\n{chunk.text}\n{' '.join(chunk.tags)}"


class KnowledgeIndex:
    def __init__(self, chunks: list[RunbookChunk], vectors: Vectors, model: str) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("every chunk needs exactly one vector")
        self.chunks = chunks
        self.vectors = vectors
        self.model = model

    @classmethod
    def build(cls, chunks: list[RunbookChunk], embedder: Embedder) -> KnowledgeIndex:
        vectors = embedder.embed([index_text(chunk) for chunk in chunks])
        return cls(chunks, vectors, embedder.name)

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "chunks.json").write_bytes(_CHUNKS.dump_json(self.chunks, indent=2))
        np.save(directory / "vectors.npy", self.vectors)
        (directory / "meta.json").write_text(json.dumps({"model": self.model}), encoding="utf-8")

    @classmethod
    def load(cls, directory: Path) -> KnowledgeIndex:
        chunks = _CHUNKS.validate_json((directory / "chunks.json").read_bytes())
        vectors = np.load(directory / "vectors.npy")
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        return cls(chunks, vectors, meta["model"])
