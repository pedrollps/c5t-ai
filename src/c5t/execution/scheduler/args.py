"""The llama-server command line for each role, from the plan (all flags from its README).

tev1 and the worker: every layer on the GPU (-ngl all), one slot (-np 1), the planned context,
a quantized KV cache (-ctk/-ctv) with flash attention on (-fa on, which a quantized V cache
needs), and prompt caching left on (the server's default) with --cache-reuse so a repeated
prefix such as L1's pinned pages is not computed again. The embedder: no GPU layers (-ngl 0),
embeddings only, last-token pooling (what Qwen3-Embedding uses), threads from the probe.
Each server listens on loopback only.
"""

from __future__ import annotations

from .budget import Model

PORTS = {"resident": 8080, "worker": 8081, "embedder": 8082}


def server(model: Model, role: str, threads: int, cache_reuse: int = 256) -> list[str]:
    argv = ["llama-server", "-m", model.file, "--host", "127.0.0.1", "--port", str(PORTS[role])]
    if model.where == "cpu":
        return [*argv, "-ngl", "0", "--embedding", "--pooling", "last", "-t", str(threads)]
    return [
        *argv,
        "-ngl",
        "all",
        "-c",
        str(model.ctx),
        "-np",
        "1",
        "-ctk",
        model.cache,
        "-ctv",
        model.cache,
        "-fa",
        "on",
        "--cache-reuse",
        str(cache_reuse),
    ]
