"""Tests for the local router client: a forced pick, small input, failures."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

from c5t.execution.gateway.router import RouterClient, auth_headers, read_status
from c5t.execution.gateway.tests.conftest import FakeLlama, make_config


def _client(tmp_path: Path, llama: FakeLlama) -> RouterClient:
    config = make_config(tmp_path)
    return RouterClient(config.router, config.models, transport=httpx.MockTransport(llama))


def test_systemone_choice(tmp_path: Path) -> None:
    from dataclasses import replace

    config = make_config(tmp_path)

    def choose(request):
        assert request.url.path == "/v1/systemone"
        body = json.loads(request.content)
        assert body["state"].startswith("check resistor")
        assert set(body["questions"]["route"]["criteria"]) == {"small", "big"}
        route = {"choice": "big", "confidence": 0.7}
        return httpx.Response(200, json={"answers": {"route": route}})

    router = replace(config.router, systemone=True)
    client = RouterClient(router, config.models, transport=httpx.MockTransport(choose))
    answer = client.choose("check resistor")
    assert (answer.model, answer.confidence) == ("big", 0.7)


def test_good_pick(tmp_path: Path) -> None:
    llama = FakeLlama("big", 0.8)
    answer = _client(tmp_path, llama).choose("refactor the solver", "status: green")
    assert (answer.model, answer.confidence, answer.reason, answer.ok) == ("big", 0.8, "", True)
    sent = json.loads(llama.requests[0].content)
    assert llama.requests[0].url.path == "/v1/chat/completions"
    schema = sent["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["model"]["enum"] == ["small", "big"]
    assert sent["model"] == "tev1-4b" and sent["temperature"] == 0
    assert "refactor the solver" in sent["messages"][1]["content"]
    assert "status: green" in sent["messages"][1]["content"]
    assert len(answer.request_sha256) == 64 and len(answer.response_sha256) == 64


def test_router_input_stays_small(tmp_path: Path) -> None:
    llama = FakeLlama()
    _client(tmp_path, llama).choose("x" * 50000)
    user_block = json.loads(llama.requests[0].content)["messages"][1]["content"]
    assert len(user_block) < 6000


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (lambda f: setattr(f, "status", 500), "router_http_500"),
        (lambda f: setattr(f, "error", httpx.ConnectError("down")), "router_down: ConnectError"),
        (lambda f: setattr(f, "raw", b"not json"), "router_bad_output"),
        (lambda f: setattr(f, "model", "gpt-9"), "router_unknown_model"),
        (lambda f: setattr(f, "confidence", 1.5), "router_bad_confidence"),
    ],
)
def test_failures_give_no_pick(tmp_path: Path, setup, reason: str) -> None:
    llama = FakeLlama()
    setup(llama)
    answer = _client(tmp_path, llama).choose("hello")
    assert not answer.ok
    assert answer.reason == reason
    assert answer.confidence is None


def test_free_text_answer_is_refused(tmp_path: Path) -> None:
    llama = FakeLlama()
    body = {"choices": [{"message": {"content": "I think big is best"}}]}
    llama.raw = json.dumps(body).encode()
    assert _client(tmp_path, llama).choose("hi").reason == "router_bad_output"


def test_auth_header_only_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("C5T_TEST_KEY", raising=False)
    assert auth_headers("C5T_TEST_KEY") == {}
    assert auth_headers("") == {}
    monkeypatch.setenv("C5T_TEST_KEY", "abc")
    assert auth_headers("C5T_TEST_KEY") == {"Authorization": "Bearer abc"}


def test_read_status() -> None:
    assert read_status(()) == ""
    ok = (sys.executable, "-c", "print('x' * 5000)")
    assert read_status(ok) == "x" * 1000
    assert read_status((sys.executable, "-c", "import sys; sys.exit(1)")) == ""
    assert read_status(("no-such-command-c5t",)) == ""
