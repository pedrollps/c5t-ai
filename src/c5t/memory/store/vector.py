"""The pluggable vector layer. Off by default and off in this version.

A vector layer adds a second ranked list to L3, merged with the FTS5 list by reciprocal rank
fusion. The PC session plugs in Qwen3-Embedding and Qwen3-Reranker through llama.cpp's
llama-server once they win on the tests; until then ``OffVectorLayer`` returns nothing and
the config refuses ``[vector] enabled = true``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class VectorLayer(Protocol):
    """What a vector layer must provide. ``index`` sees live items only."""

    name: str

    def index(self, docs: Sequence[tuple[str, str]]) -> None: ...

    def search(self, text: str, k: int) -> list[tuple[str, float]]: ...


class OffVectorLayer:
    """The default: indexes nothing, finds nothing."""

    name = "off"

    def index(self, docs: Sequence[tuple[str, str]]) -> None:
        del docs

    def search(self, text: str, k: int) -> list[tuple[str, float]]:
        del text, k
        return []


def rrf(lists: Sequence[Sequence[str]], k: int = 60, limit: int = 50) -> list[str]:
    """Reciprocal rank fusion of ranked id lists; ties keep first-seen order."""
    scores: dict[str, float] = {}
    for ranked in lists:
        for rank, item_id in enumerate(ranked):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank + 1)
    order = {item_id: n for n, item_id in enumerate(scores)}
    return sorted(scores, key=lambda i: (-scores[i], order[i]))[:limit]
