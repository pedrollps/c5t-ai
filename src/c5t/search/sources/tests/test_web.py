"""Open-web search: a local SearXNG finds pages, trafilatura reads them, ranked below papers."""

from __future__ import annotations

import json
import sys
import types

import pytest

from c5t.search.sources import web
from c5t.search.sources.cli import main

ROWS = {
    "results": [
        {"url": "https://example.org/cvt", "title": "CVT basics", "content": "belt", "engine": "x"},
        {"url": "ftp://old.example/file", "title": "old"},
    ]
}


class _Answer:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


@pytest.fixture
def searx(monkeypatch) -> list[str]:
    asked: list[str] = []

    def urlopen(address, timeout):
        asked.append(address)
        return _Answer(json.dumps(ROWS).encode())

    monkeypatch.setattr(web.urllib.request, "urlopen", urlopen)
    return asked


@pytest.fixture
def pages(monkeypatch) -> None:
    fake = types.SimpleNamespace(
        fetch_url=lambda url: None if "empty" in url else "<html>CVT text</html>",
        extract=lambda page: "CVT text",
    )
    monkeypatch.setitem(sys.modules, "trafilatura", fake)


def test_search_keeps_web_pages_only_and_ranks_them_low(searx) -> None:
    rows = web.search("belt CVT re-engage")
    assert [r["url"] for r in rows] == ["https://example.org/cvt"]
    assert rows[0]["rank"].startswith("web: below papers")
    assert "format=json" in searx[0] and searx[0].startswith(web.DEFAULT_URL)


def test_only_a_local_searxng(monkeypatch) -> None:
    with pytest.raises(web.WebError, match="loopback"):
        web.searxng_url("https://searx.example.com")
    monkeypatch.setenv("C5T_SEARXNG_URL", "http://localhost:9000/")
    assert web.searxng_url() == "http://localhost:9000"
    with pytest.raises(web.WebError, match="say what"):
        web.search(" ")


def test_searxng_down(monkeypatch) -> None:
    def down(address, timeout):
        raise OSError("refused")

    monkeypatch.setattr(web.urllib.request, "urlopen", down)
    with pytest.raises(web.WebError, match="did not answer"):
        web.search("x")


@pytest.mark.usefixtures("searx", "pages")
def test_read_pages_with_their_hash() -> None:
    out = web.run("belt", read_top=1)
    page = out["results"][0]["page"]
    assert page["text"] == "CVT text" and page["text_sha256"].startswith("sha256:")
    assert web.read("https://empty.example")["error"].startswith("nothing readable")


def test_no_trafilatura(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "trafilatura", None)
    with pytest.raises(web.WebError, match="trafilatura"):
        web.read("https://example.org")


@pytest.mark.usefixtures("searx")
def test_command_line(capsys, monkeypatch) -> None:
    assert main(["web", "belt", "--limit", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["title"] == "CVT basics"
    assert main(["web", "belt", "--searxng", "https://remote.example"]) == 2
