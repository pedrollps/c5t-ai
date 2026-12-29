"""Checks a service through the tunnel: alive, right model, key required, answers in shape."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

from c5t.execution.oracle.settings import Service

if TYPE_CHECKING:
    import httpx

SHAPE = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


def _get(client: httpx.Client, path: str, key: str) -> httpx.Response:
    return client.get(path, headers={"Authorization": f"Bearer {key}"} if key else {})


def probe(
    service: Service, transport: httpx.BaseTransport | None = None, timeout: float = 60
) -> dict:
    import httpx  # 110 ms at start: only when probing

    key = os.environ.get(service.api_key_env, "")
    base = f"http://127.0.0.1:{service.local_port}"
    seen: dict[str, object] = {"service": service.name, "url": base}
    try:
        with httpx.Client(base_url=base, timeout=timeout, transport=transport) as c:
            seen["health"] = _get(c, "/health", "").status_code
            seen["without_key"] = _get(c, "/v1/models", "").status_code
            models = _get(c, "/v1/models", key)
            seen["models"] = sorted(m.get("id", "") for m in models.json().get("data", []))
            seen["shape"] = _shaped(c, service.alias, key)
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "status": "FAIL",
            "reason": f"no answer through the tunnel: {type(exc).__name__}",
            "evidence": seen,
        }
    return _verdict(service, seen, bool(key))


def _shaped(c: httpx.Client, alias: str, key: str) -> bool:
    body = {
        "model": alias,
        "temperature": 0,
        "max_tokens": 64,
        "seed": 0,
        "messages": [{"role": "user", "content": "Reply with ok true."}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "ok", "strict": True, "schema": SHAPE},
        },
    }
    r = c.post("/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
    try:
        content = json.loads(r.json()["choices"][0]["message"]["content"])
    except (ValueError, KeyError, IndexError, TypeError):
        return False
    return isinstance(content, dict) and set(content) == {"ok"} and isinstance(content["ok"], bool)


def _verdict(service: Service, seen: dict, has_key: bool) -> dict:
    problems = []
    if seen["health"] != 200:
        problems.append("health check did not answer 200")
    if service.alias not in seen["models"]:
        problems.append(f"model {service.alias} not served (got {seen['models']})")
    if seen["without_key"] != 401:
        problems.append("the server answers without its key")
    if not has_key:
        problems.append(f"{service.api_key_env} is empty on this machine")
    if not seen["shape"]:
        problems.append("the answer did not keep the requested JSON shape")
    status = "FAIL" if problems else "PASS"
    reason = (
        "; ".join(problems)
        or f"{service.alias} answers through the tunnel, key required, shape kept"
    )
    return {"status": status, "reason": reason, "evidence": seen}
