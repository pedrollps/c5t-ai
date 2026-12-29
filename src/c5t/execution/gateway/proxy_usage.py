"""Reads token counts out of an OpenAI-format answer the proxy relays (JSON body or SSE stream).

The proxy is the one place that sees every model call's own usage report, so it is the
source for tokens per agent. Nothing is guessed: no usage block means counts stay None.
"""

from __future__ import annotations

import json
from typing import Any

from c5t.core import call_record

MAX_LINE = 1 << 20  # an SSE line longer than this is not a usage chunk; drop it


def from_openai(usage: Any) -> dict[str, Any]:
    """OpenAI `usage` block -> c5t usage counts (source proxy)."""
    if not isinstance(usage, dict):
        return call_record.usage()
    prompt = usage.get("prompt_tokens_details")
    completion = usage.get("completion_tokens_details")
    return call_record.usage(
        "proxy",
        input_tokens=_int(usage.get("prompt_tokens")),
        cached_input_tokens=_int(prompt.get("cached_tokens") if isinstance(prompt, dict) else None),
        output_tokens=_int(usage.get("completion_tokens")),
        reasoning_tokens=_int(
            completion.get("reasoning_tokens") if isinstance(completion, dict) else None
        ),
    )


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def from_body(data: bytes) -> dict[str, Any]:
    try:
        body = json.loads(data)
    except ValueError:
        return call_record.usage()
    return from_openai(body.get("usage") if isinstance(body, dict) else None)


class StreamUsage:
    """Fed the raw SSE bytes as they pass; keeps the last `usage` block any chunk carried."""

    def __init__(self) -> None:
        self._buffer = b""
        self._usage: Any = None

    def feed(self, chunk: bytes) -> None:
        self._buffer += chunk
        *lines, self._buffer = self._buffer.split(b"\n")
        if len(self._buffer) > MAX_LINE:
            self._buffer = b""
        for line in lines:
            self._line(line)

    def _line(self, line: bytes) -> None:
        line = line.strip()
        if not line.startswith(b"data:") or b'"usage"' not in line:
            return
        try:
            event = json.loads(line[5:])
        except ValueError:
            return
        if isinstance(event, dict) and isinstance(event.get("usage"), dict):
            self._usage = event["usage"]

    def counts(self) -> dict[str, Any]:
        if self._buffer:
            self._line(self._buffer)
            self._buffer = b""
        return from_openai(self._usage)
