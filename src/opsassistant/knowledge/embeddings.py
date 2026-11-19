"""Sentence embeddings from a small local model (ADR-0008).

`make setup` downloads the model once; after that it loads from the local cache and
never touches the network.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

Vectors = npt.NDArray[np.float32]


def data_dir(environ: Mapping[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    return Path(environ.get("OPSASSISTANT_DATA_DIR", ".data"))


class Embedder(Protocol):
    @property
    def name(self) -> str: ...

    def embed(self, texts: list[str]) -> Vectors:
        """One unit-length row per text."""
        ...


class FastEmbedder:
    def __init__(self, model_name: str, cache_dir: Path, local_files_only: bool) -> None:
        from fastembed import TextEmbedding  # imported here: loading it is slow

        self._name = model_name
        self._model = TextEmbedding(
            model_name, cache_dir=str(cache_dir), local_files_only=local_files_only
        )

    @classmethod
    def from_cache(cls, environ: Mapping[str, str] | None = None) -> FastEmbedder:
        """Load the model downloaded at setup. Fails rather than downloading."""
        return cls._configured(environ, local_files_only=True)

    @classmethod
    def download(cls, environ: Mapping[str, str] | None = None) -> FastEmbedder:
        return cls._configured(environ, local_files_only=False)

    @classmethod
    def _configured(cls, environ: Mapping[str, str] | None, local_files_only: bool) -> FastEmbedder:
        """The model named by EMBEDDING_MODEL, cached under the data folder."""
        environ = os.environ if environ is None else environ
        name = environ.get("EMBEDDING_MODEL", DEFAULT_MODEL)
        return cls(name, data_dir(environ) / "models", local_files_only=local_files_only)

    @property
    def name(self) -> str:
        return self._name

    def embed(self, texts: list[str]) -> Vectors:
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        result: Vectors = (vectors / np.maximum(norms, 1e-12)).astype(np.float32)
        return result
