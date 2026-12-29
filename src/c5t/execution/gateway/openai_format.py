"""OpenAI chat-completions response shapes the harness expects."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from typing import Any


def completion(model: str, content: str, extra: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "c5t": extra,
    }


def stream_chunks(model: str, content: str, extra: dict[str, Any]) -> Iterator[bytes]:
    """The whole answer as one SSE stream: role, content, stop, [DONE]."""
    base = {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
    }
    deltas = [({"role": "assistant"}, None), ({"content": content}, None), ({}, "stop")]
    for delta, finish in deltas:
        chunk = {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if finish:
            chunk["c5t"] = extra
        yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode()
    yield b"data: [DONE]\n\n"


def error(message: str, kind: str, code: str) -> dict[str, Any]:
    return {"error": {"message": message, "type": kind, "code": code}}
