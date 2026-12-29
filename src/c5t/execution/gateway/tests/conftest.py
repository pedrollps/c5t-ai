"""Shared test helpers. Every test runs offline: sockets are blocked, llama-server is an
httpx MockTransport and the CLIs are tests/fake_cli.py."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from c5t.execution.gateway import config as cfgmod
from c5t.execution.gateway.receipts import ReceiptLog
from c5t.execution.gateway.router import RouterClient
from c5t.execution.gateway.service import Service

HERE = Path(__file__).parent
FAKE = str(HERE / "fake_cli.py")
EXAMPLE = HERE.parent / "gateway.example.toml"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("network is blocked in tests")

    connect = socket.socket.connect
    pair = getattr(socket, "_fallback_socketpair", None)

    def guarded(sock, address):
        # Windows asyncio uses the stdlib loopback pair to wake its event loop.
        if pair and sys._getframe(1).f_code is pair.__code__:
            return connect(sock, address)
        return refuse()

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _toml_list(items: list[str]) -> str:
    return json.dumps(items)


def config_text(extra: str = "", min_confidence: float = 0.6) -> str:
    # The Windows venv launcher can leave a child holding the capture pipes on timeout.
    python = getattr(sys, "_base_executable", sys.executable)
    worker = _toml_list([python, FAKE, "--model", "{model}", "{prompt}"])
    helper = _toml_list([python, FAKE, "--model", "{model}", "{prompt}"])
    return f"""
[gateway]
alias = "c5t/auto"
receipts = "receipts/calls.jsonl"
workdir = "."
max_prompt_chars = 2000

[router]
base_url = "http://127.0.0.1:8080/v1"
model = "tev1-4b"
min_confidence = {min_confidence}

[worker]
adapter = "fake"
default_model = "small"
timeout_s = 2

[worker.adapters.fake]
command = {worker}

[worker.env]
FAKE_EXTRA = "from-config"

[[models]]
name = "small"
context = 64000
about = "questions"

[[models]]
name = "big"
context = 128000
about = "large code changes"
review = true

[[rules]]
pattern = "(?i)^/big\\\\b"
model = "big"

[helpers.cloud]
label = "Cloud"
model = "large"
command = {helper}
{extra}
"""


def make_config(tmp_path: Path, extra: str = "", min_confidence: float = 0.6) -> cfgmod.Config:
    path = tmp_path / "gateway.toml"
    path.write_text(config_text(extra, min_confidence), encoding="utf-8")
    return cfgmod.load(path)


class FakeLlama:
    """llama-server stand-in: answers /chat/completions with a fixed route pick."""

    def __init__(self, model: str = "big", confidence: float = 0.9) -> None:
        self.model = model
        self.confidence = confidence
        self.status = 200
        self.raw: bytes | None = None
        self.error: Exception | None = None
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.raw is not None:
            return httpx.Response(self.status, content=self.raw)
        pick = json.dumps({"model": self.model, "confidence": self.confidence})
        body = {"choices": [{"message": {"role": "assistant", "content": pick}}]}
        return httpx.Response(self.status, json=body)


def make_service(tmp_path: Path, llama: FakeLlama | None = None, **kw: Any) -> Service:
    config = make_config(tmp_path, **kw)
    transport = httpx.MockTransport(llama or FakeLlama())
    router = RouterClient(config.router, config.models, transport=transport)
    return Service(config, router, ReceiptLog(config.receipts))


def read_receipts(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def user(text: str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": text}]
