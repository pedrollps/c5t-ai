"""Tests for the HTTP gateway: routed and streamed turns, helpers, preflight, proxy."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from c5t.core import call_schema
from c5t.execution.gateway.app import MAX_BODY, create_app
from c5t.execution.gateway.router import RouterClient
from c5t.execution.gateway.tests.conftest import FakeLlama, make_service, read_receipts, user


class FakeUpstream:
    """llama-server for the pass-through path."""

    def __init__(self) -> None:
        self.down = False
        self.seen: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused")
        body = json.loads(request.content)
        self.seen.append(body)
        if body.get("stream"):
            sse = (
                b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
                b'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":2}}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        usage = {"prompt_tokens": 11, "completion_tokens": 4}
        message = {"message": {"content": "local answer"}}
        return httpx.Response(200, json={"choices": [message], "usage": usage})


@pytest.fixture
def setup(tmp_path: Path):
    llama = FakeLlama("big", 0.9)
    service = make_service(tmp_path, llama)
    upstream = FakeUpstream()
    app = create_app(service.config, service, proxy_transport=httpx.MockTransport(upstream))
    with TestClient(app) as client:
        yield client, service, upstream


def _chat(client: TestClient, messages, **kw):
    return client.post(
        "/v1/chat/completions", json={"model": "c5t/auto", "messages": messages, **kw}
    )


def test_health_and_models(setup) -> None:
    client, _, _ = setup
    assert client.get("/health").json() == {"status": "ok"}
    models = client.get("/v1/models").json()
    assert [m["id"] for m in models["data"]] == ["c5t/auto", "tev1-4b"]
    assert models["c5t"]["max_prompt_tokens"] == 64000


def test_turn_runs_the_routed_worker(setup) -> None:
    client, service, _ = setup
    response = _chat(client, user("refactor the solver"))
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "c5t/auto"
    assert body["choices"][0]["message"]["content"] == "worker big: refactor the solver"
    assert body["c5t"]["model"] == "big" and body["c5t"]["source"] == "router"
    [line] = read_receipts(service.config.receipts)
    assert call_schema.problems(line) == []
    assert line["kind"] == "turn" and line["id"] == body["c5t"]["receipt_id"]
    assert line["agent"] == "fake" and line["exit_code"] == 0 and line["role"] == "author"
    assert line["detail"]["router"]["ok"] is True
    assert "refactor" not in json.dumps(line)


def test_streaming_turn(setup) -> None:
    client, _, _ = setup
    response = _chat(client, user("hello"), stream=True)
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [e for e in response.text.split("\n\n") if e]
    assert events[-1] == "data: [DONE]"
    chunks = [json.loads(e.removeprefix("data: ")) for e in events[:-1]]
    assert chunks[1]["choices"][0]["delta"]["content"] == "worker big: hello"
    assert chunks[2]["choices"][0]["finish_reason"] == "stop"


def test_helper_answer_is_labelled(setup) -> None:
    client, service, _ = setup
    body = _chat(client, user("@cloud check this plan")).json()
    assert (
        body["choices"][0]["message"]["content"] == "Cloud [LARGE]\n\nworker large: check this plan"
    )
    [line] = read_receipts(service.config.receipts)
    assert line["detail"]["route"]["source"] == "helper" and line["detail"]["router"] is None
    assert line["agent"] == "cloud" and line["role"] == "helper"


def test_failed_preflight_refuses_the_worker_turn(setup) -> None:
    client, service, _ = setup
    service.config = replace(service.config, worker_preflight=(sys.executable, "-c", "exit(1)"))
    response = _chat(client, user("write the patch"))
    assert response.status_code == 502 and "preflight failed" in response.text
    [line] = read_receipts(service.config.receipts)
    assert line["status"] == "FAILED" and line["exit_code"] is None


def test_worker_failure_keeps_partial_output_and_an_error_receipt(setup) -> None:
    client, service, _ = setup
    response = _chat(client, user("please FAIL now"))
    assert response.status_code == 200  # partial output still comes back
    assert response.json()["choices"][0]["message"]["content"] == "partial output"
    [line] = read_receipts(service.config.receipts)
    assert line["status"] == "FAILED" and line["exit_code"] == 3


def test_worker_with_no_output_is_502(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    client, service, _ = setup
    monkeypatch.setattr(service.launchers["worker"], "timeout_s", 0.3)
    response = _chat(client, user("SLEEP"))
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "worker_failed"


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        (b"not json", 400),
        (b"[1, 2]", 400),
        (json.dumps({"model": "gpt-9", "messages": []}).encode(), 404),
        (json.dumps({"model": "c5t/auto", "messages": []}).encode(), 400),
        (b"x" * (MAX_BODY + 1), 400),
    ],
)
def test_bad_requests(setup, payload: bytes, status: int) -> None:
    client, _, _ = setup
    response = client.post("/v1/chat/completions", content=payload)
    assert response.status_code == status
    assert "error" in response.json()


def test_route_endpoint(setup) -> None:
    client, service, _ = setup
    decision = client.post("/v1/route", json={"text": "/big do it"}).json()
    assert decision["model"] == "big" and decision["source"] == "rule"
    review = client.post("/v1/route", json={"review_of": "big"}).json()
    assert review["model"] == "small" and review["source"] == "review"
    assert client.post("/v1/route", json={"messages": "nope"}).status_code == 400
    kinds = [line["kind"] for line in read_receipts(service.config.receipts)]
    assert kinds == ["route", "route"]


def test_proxy_passes_through_and_records(setup) -> None:
    client, service, upstream = setup
    body = {"model": "tev1-4b", "messages": user("hi")}
    response = client.post("/v1/chat/completions", json=body)
    assert response.json()["choices"][0]["message"]["content"] == "local answer"
    assert upstream.seen == [body]
    [line] = read_receipts(service.config.receipts)
    assert call_schema.problems(line) == []
    assert line["kind"] == "proxy" and line["detail"]["upstream"] == {
        "path": "/chat/completions",
        "status": 200,
    }
    assert line["usage"]["input_tokens"] == 11 and line["usage"]["source"] == "proxy"


def test_proxy_stream_relays_bytes(setup) -> None:
    client, service, _ = setup
    body = {"model": "tev1-4b", "messages": user("hi"), "stream": True}
    with client.stream("POST", "/v1/chat/completions", json=body) as response:
        data = b"".join(response.iter_bytes())
    assert data.endswith(b"data: [DONE]\n\n")
    [line] = read_receipts(service.config.receipts)
    assert line["kind"] == "proxy" and line["status"] == "OK"
    assert line["usage"]["output_tokens"] == 2 and line["agent"] == "tev1-4b"


def test_proxy_upstream_down(setup) -> None:
    client, service, upstream = setup
    upstream.down = True
    response = client.post("/v1/chat/completions", json={"model": "tev1-4b", "messages": user("x")})
    assert response.status_code == 502
    [line] = read_receipts(service.config.receipts)
    assert line["status"] == "FAILED" and line["error"].startswith("upstream_down")


def test_key_value_never_reaches_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_LLAMA_KEY", "super-secret-value")
    llama = FakeLlama()
    service = make_service(tmp_path, llama)
    router_cfg = replace(service.config.router, api_key_env="C5T_LLAMA_KEY")
    service.router = RouterClient(router_cfg, service.config.models, httpx.MockTransport(llama))
    service.chooser.router = service.router
    service.turn(user("hello"))
    assert llama.requests[0].headers["authorization"] == "Bearer super-secret-value"
    assert "super-secret-value" not in service.config.receipts.read_text("utf-8")
