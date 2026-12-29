"""Tests for reading token counts out of OpenAI-format answers (JSON and SSE)."""

from __future__ import annotations

import json

from c5t.execution.gateway import proxy_usage

USAGE = {
    "prompt_tokens": 120,
    "completion_tokens": 30,
    "prompt_tokens_details": {"cached_tokens": 100},
    "completion_tokens_details": {"reasoning_tokens": 7},
}


def test_json_body() -> None:
    counts = proxy_usage.from_body(json.dumps({"usage": USAGE}).encode())
    assert counts == {
        "input_tokens": 120,
        "cached_input_tokens": 100,
        "output_tokens": 30,
        "reasoning_tokens": 7,
        "source": "proxy",
    }


def test_missing_or_bad_usage_is_none_not_zero() -> None:
    for body in (b"not json", b"[]", b"{}", json.dumps({"usage": {"prompt_tokens": -4}}).encode()):
        counts = proxy_usage.from_body(body)
        assert counts["source"] == "none" and counts["input_tokens"] is None


def test_stream_keeps_last_usage_even_split_across_chunks() -> None:
    events = [
        {"choices": [{"delta": {"content": "hi"}}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 1}},
        {"choices": [], "usage": USAGE},
    ]
    raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events) + b"data: [DONE]"
    stream = proxy_usage.StreamUsage()
    for i in range(0, len(raw), 7):
        stream.feed(raw[i : i + 7])
    assert stream.counts()["input_tokens"] == 120


def test_stream_without_usage() -> None:
    stream = proxy_usage.StreamUsage()
    stream.feed(b'data: {"choices": []}\n\ndata: {"usage": oops}\n')
    assert stream.counts()["source"] == "none"
