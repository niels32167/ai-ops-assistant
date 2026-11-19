"""Okapi BM25 keyword scoring. Small enough to read in one sitting.

Tokens keep identifiers whole (``disk_usage_high``, ``app-test-01``) and also add
their parts, so both the exact identifier and its words can match.
"""

from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN = re.compile(r"\w+(?:[-.]\w+)*")
# fmt: off
_STOPWORDS = frozenset(
    {
        # English
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "for", "from", "has", "have",
        "i", "in", "is", "it", "its", "my", "not", "of", "on", "or", "the", "this", "to",
        "was", "with",
        # Danish
        "og", "det", "en", "er", "jeg", "på", "til",
    }
)
# fmt: on


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for token in _TOKEN.findall(text.lower()):
        parts = [p for p in re.split(r"[-._]", token) if p]
        if len(parts) > 1:
            tokens.append(token)
        tokens.extend(parts)
    return [t for t in tokens if t not in _STOPWORDS]


class BM25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self._k1 = k1
        self._b = b
        self._docs = [Counter(tokenize(doc)) for doc in documents]
        self._lengths = [sum(doc.values()) for doc in self._docs]
        self._average_length = sum(self._lengths) / max(len(self._docs), 1)
        frequency: Counter[str] = Counter()
        for doc in self._docs:
            frequency.update(doc.keys())
        n = len(self._docs)
        self._idf = {
            term: math.log(1 + (n - count + 0.5) / (count + 0.5))
            for term, count in frequency.items()
        }

    def scores(self, query: str) -> list[float]:
        terms = set(tokenize(query))
        result = []
        for doc, length in zip(self._docs, self._lengths, strict=True):
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf:
                    norm = self._k1 * (1 - self._b + self._b * length / self._average_length)
                    score += self._idf[term] * tf * (self._k1 + 1) / (tf + norm)
            result.append(score)
        return result
