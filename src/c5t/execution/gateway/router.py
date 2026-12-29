"""The router: asks the local model on llama-server which worker model runs this turn.

The answer is forced into JSON by a schema whose model field is an enum of the configured
names, so the router can only pick, never write. Any failure returns no pick and a reason;
the caller then uses the default model.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from c5t.core.hashing import sha256_bytes

from .config import ModelEntry, RouterConfig
from .messages import shorten_middle

if TYPE_CHECKING:
    import httpx

SYSTEM = (
    "You route one engineering request to one worker model. Read the request, the short "
    "status and the model list. Answer only with JSON: the model name and your confidence "
    "from 0 to 1. Pick the cheapest model that can do the work well."
)
STATUS_CHARS = 1000
STATUS_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class RouterAnswer:
    model: str
    confidence: float | None
    reason: str
    latency_ms: int
    request_sha256: str
    response_sha256: str

    @property
    def ok(self) -> bool:
        return bool(self.model)

    def record(self, router_model: str) -> dict[str, object]:
        return {
            "model": router_model,
            "ok": self.ok,
            "latency_ms": self.latency_ms,
            "request_sha256": self.request_sha256,
            "response_sha256": self.response_sha256,
        }


def auth_headers(api_key_env: str) -> dict[str, str]:
    """Bearer header from the named env var, if set. The value is never logged."""
    key = os.environ.get(api_key_env, "") if api_key_env else ""
    return {"Authorization": f"Bearer {key}"} if key else {}


def read_status(command: tuple[str, ...]) -> str:
    """Short project status for the router (e.g. `c5t status --json`). Empty on any error."""
    if not command:
        return ""
    try:
        done = subprocess.run(  # noqa: S603 - argv from the config, no shell
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=STATUS_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()[:STATUS_CHARS] if done.returncode == 0 else ""


class RouterClient:
    def __init__(
        self,
        config: RouterConfig,
        models: tuple[ModelEntry, ...],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        import httpx  # 70 ms at start: only when a router client is made

        self._http_error = httpx.HTTPError
        self.config = config
        self.models = models
        self._client = httpx.Client(
            base_url=config.base_url,
            timeout=config.timeout_s,
            trust_env=False,  # This endpoint is restricted to loopback.
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def body(self, request_text: str, status: str) -> dict[str, object]:
        if self.config.systemone:
            criteria = {m.name: m.about or m.name for m in self.models}
            question = {
                "type": "choice",
                "instructions": "Choose the cheapest capable worker for this request.",
                "criteria": criteria,
            }
            state = shorten_middle(request_text + "\n" + status, self.config.max_input_chars)
            return {"state": state, "questions": {"route": question}}
        listing = "\n".join(f"- {m.name}: {m.about}" for m in self.models)
        room = max(self.config.max_input_chars - len(listing) - len(status) - 40, 200)
        user = (
            f"Request:\n{shorten_middle(request_text, room)}\n\n"
            f"Status:\n{status or '(none)'}\n\nModels:\n{listing}"
        )
        schema = {
            "type": "object",
            "properties": {
                "model": {"type": "string", "enum": [m.name for m in self.models]},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["model", "confidence"],
            "additionalProperties": False,
        }
        return {
            "model": self.config.model,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": 64,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "route", "strict": True, "schema": schema},
            },
        }

    def choose(self, request_text: str, status: str = "") -> RouterAnswer:
        payload = json.dumps(self.body(request_text, status)).encode("utf-8")
        started = time.monotonic()
        try:
            response = self._client.post(
                "/systemone" if self.config.systemone else "/chat/completions",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    **auth_headers(self.config.api_key_env),
                },
            )
        except self._http_error as exc:
            return self._answer("", None, f"router_down: {type(exc).__name__}", started, payload)
        reply = response.content
        if response.status_code != 200:
            return self._answer(
                "", None, f"router_http_{response.status_code}", started, payload, reply
            )
        model, confidence, reason = self._parse(reply)
        return self._answer(model, confidence, reason, started, payload, reply)

    def _parse(self, reply: bytes) -> tuple[str, float | None, str]:
        try:
            data = json.loads(reply)
            if self.config.systemone:
                pick = data["answers"]["route"]
                model = str(pick["choice"])
            else:
                pick = json.loads(data["choices"][0]["message"]["content"])
                model = str(pick["model"])
            confidence = float(pick["confidence"])
        except (ValueError, KeyError, IndexError, TypeError):
            return "", None, "router_bad_output"
        if model not in {m.name for m in self.models}:
            return "", None, "router_unknown_model"
        if not 0.0 <= confidence <= 1.0:
            return "", None, "router_bad_confidence"
        return model, confidence, ""

    @staticmethod
    def _answer(
        model: str,
        confidence: float | None,
        reason: str,
        started: float,
        payload: bytes,
        reply: bytes = b"",
    ) -> RouterAnswer:
        latency = int((time.monotonic() - started) * 1000)
        return RouterAnswer(
            model, confidence, reason, latency, sha256_bytes(payload), sha256_bytes(reply)
        )
