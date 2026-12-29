"""Shared test helpers. Every test runs with the network blocked."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-network", action="store_true", help="run tests marked network")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-network"):
        return
    skip = pytest.mark.skip(reason="needs --run-network")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "network" in request.keywords:
        return

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class FakeResponse:
    """Just enough of a requests / httpx response for the three libraries."""

    def __init__(self, body: bytes, status_code: int = 200) -> None:
        self.content = body
        self.text = body.decode("utf-8")
        self.status_code = status_code
        ctype = "application/json"
        self.headers = {"Content-Type": ctype, "content-type": ctype}

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def fixture_json(name: str) -> Any:
    return json.loads(fixture_bytes(name))


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch):
    """Serve a fixture file for every GET the libraries make; record the URLs asked for."""
    import httpx2
    import requests

    urls: list[str] = []

    def install(name: str) -> list[str]:
        body = fixture_bytes(name)

        def fake_get(*args: Any, **_kwargs: Any) -> FakeResponse:
            url = args[1] if len(args) > 1 and not isinstance(args[0], str) else args[0]
            urls.append(str(url))
            return FakeResponse(body)

        monkeypatch.setattr(requests.Session, "get", fake_get)
        monkeypatch.setattr(httpx2, "get", fake_get)
        return urls

    return install


@pytest.fixture
def arxiv_results(served) -> list[Any]:
    """arxiv.Result objects parsed by the real arxiv.py from the fixture feed."""
    from c5t.search.sources.adapters import arxiv_source

    served("arxiv_feed.xml")
    return arxiv_source.fetch_results("pendulum period", 2)


@pytest.fixture
def raw_fetchers(arxiv_results) -> dict[str, Any]:
    """Fetchers for the check, each returning the library-shaped fixture records."""
    crossref = fixture_json("crossref_works.json")["message"]["items"]
    openalex = fixture_json("openalex_works.json")["results"]
    s2 = fixture_json("s2_search.json")["data"]
    return {
        "arxiv": lambda _q, n: arxiv_results[:n],
        "crossref": lambda _q, n: crossref[:n],
        "openalex": lambda _q, n: openalex[:n],
        "semantic_scholar": lambda _q, n: s2[:n],
    }
