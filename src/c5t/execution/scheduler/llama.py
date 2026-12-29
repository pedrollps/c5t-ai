"""Calls to a local llama-server: output held to a JSON schema, and prompt-cache use measured.

With "response_format": {"type": "json_schema", ...} llama-server turns the schema into a
grammar and samples only tokens that keep the output valid, so even a weak model returns
JSON of the right shape; the answer is still checked with jsonschema here. A model only fills
the words of a receipt (method, claim, origin); c5t computes every hash and id itself.
"cache_prompt": true (the server's default) keeps the slot's KV cache between calls, so a
prompt that starts the same way as the last one only computes the new part; the server
reports the reused tokens as timings.cache_n, which is returned with the answer.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any

import jsonschema


class SchemaError(ValueError):
    """The server's answer didn't match the schema (it shouldn't, with the grammar on)."""


@dataclass(frozen=True)
class Answer:
    content: str
    data: Any | None  # parsed JSON when a schema was given
    prompt_tokens: int
    cached_tokens: int  # reused from the slot's cache (timings.cache_n)
    prompt_ms: float
    predicted_ms: float


def chat(
    base_url: str,
    messages: list[dict],
    schema: dict | None = None,
    max_tokens: int = 256,
    cache_prompt: bool = True,
    timeout: float = 120.0,
    seed: int = 0,
) -> Answer:
    """OpenAI-style chat (the model's own chat template), output held to schema if given."""
    body: dict[str, Any] = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "seed": seed,
        "cache_prompt": cache_prompt,
    }
    if schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "out", "schema": schema},
        }
    out = _post(base_url, "/v1/chat/completions", body, timeout)
    return _answer(out["choices"][0]["message"]["content"] or "", out, schema)


def complete(
    base_url: str,
    prompt: str,
    schema: dict | None = None,
    max_tokens: int = 256,
    cache_prompt: bool = True,
    timeout: float = 120.0,
    seed: int = 0,
) -> Answer:
    """Raw completion (no chat template): the prompt text as is, output held to schema."""
    body: dict[str, Any] = {
        "prompt": prompt,
        "n_predict": max_tokens,
        "temperature": 0,
        "seed": seed,
        "cache_prompt": cache_prompt,
    }
    if schema is not None:
        body["json_schema"] = schema
    out = _post(base_url, "/completion", body, timeout)
    return _answer(out.get("content", ""), out, schema)


def _post(base_url: str, path: str, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(  # noqa: S310 (a loopback llama-server)
        f"{base_url.rstrip('/')}{path}",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310
        return json.loads(reply.read())


def _answer(content: str, out: dict, schema: dict | None) -> Answer:
    timings = out.get("timings", {})
    data = _checked(content, schema) if schema is not None else None
    return Answer(
        content,
        data,
        int(timings.get("prompt_n", 0)),
        int(timings.get("cache_n", 0)),
        float(timings.get("prompt_ms", 0.0)),
        float(timings.get("predicted_ms", 0.0)),
    )


def _checked(content: str, schema: dict) -> Any:
    try:
        data = json.loads(content)
        jsonschema.validate(data, schema)
    except (json.JSONDecodeError, jsonschema.ValidationError) as exc:
        raise SchemaError(f"answer doesn't match the schema: {exc}") from exc
    return data


def text(most: int) -> dict:
    """A string of printable ASCII and Latin-1 letters (Portuguese accents), at most `most` long.

    Measured with a stand-in model (c5t-llama-2026-12-26): llama.cpp held a length written as a
    pattern ({0,n}) every time, but not one written as maxLength or one open to any character
    (the stand-in then wrote broken UTF-8 that came out longer). So lengths go in the pattern.
    """
    return {"type": "string", "pattern": f"^[ -~\u00c0-\u00ff]{{0,{most}}}$"}


RECEIPT_WORDS = {
    "type": "object",
    "properties": {
        "claim": text(200),
        "method": text(80),
        "origin": {"enum": ["CITED", "DERIVED", "COMPUTED", "MEASURED", "SYNTHETIC", "HYPOTHESIS"]},
        "limit": text(120),
    },
    "required": ["claim", "method", "origin"],
    "additionalProperties": False,
}
