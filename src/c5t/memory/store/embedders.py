"""Turns text into vectors for the galaxy: a local llama.cpp server, or a stand-in for tests.

Vectors only help find things; they are never evidence. ``HashEmbedder`` needs nothing (a
hashed bag of words, the same text always gives the same vector) and is what the cloud tests
use. ``LlamaEmbedder`` asks llama.cpp's own server (``/v1/embeddings``) on the PC, the local
embedding model the owner approved. Either can be swapped without touching the galaxy.
"""

from __future__ import annotations

import hashlib
import json
import math
import urllib.request
from collections.abc import Sequence
from typing import Protocol

from .text import tokens

DIMS = 256


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def normalize(vec: Sequence[float]) -> list[float]:
    size = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / size for v in vec]


class HashEmbedder:
    """Stand-in: each word adds to one of 256 slots chosen by its sha256 (sign from one bit)."""

    name = "hash-256"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * DIMS
            for word in tokens(text):
                digest = hashlib.sha256(word.encode()).digest()
                vec[digest[0] % DIMS] += 1.0 if digest[1] & 1 else -1.0
            out.append(normalize(vec))
        return out


class LlamaEmbedder:
    """llama.cpp's server on the PC (loopback): POST /v1/embeddings, OpenAI format."""

    def __init__(self, base_url: str, model: str, timeout: float = 60.0) -> None:
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout
        self.name = f"llama:{model}"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        body = json.dumps({"model": self.model, "input": list(texts)}).encode()
        request = urllib.request.Request(  # noqa: S310 (a configured loopback server)
            f"{self.base_url}/v1/embeddings", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as answer:  # noqa: S310
            rows = json.loads(answer.read())["data"]
        return [normalize(r["embedding"]) for r in sorted(rows, key=lambda r: r["index"])]


def make_embedder(cfg: dict) -> Embedder:
    """[galaxy] embedder = "hash" (the stand-in, default) or "llama" (base_url, model)."""
    if cfg.get("embedder", "hash") == "llama":
        return LlamaEmbedder(str(cfg["base_url"]), str(cfg["model"]))
    return HashEmbedder()
