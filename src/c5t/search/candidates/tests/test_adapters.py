"""Scholarly-API adapters from recorded fixture responses; no network."""

from __future__ import annotations

import ast
import asyncio
import socket
import urllib.parse
from pathlib import Path

import pytest

from c5t.search.candidates import parse_candidates
from c5t.search.candidates.adapters import ADAPTERS, AdapterError, arxiv, base, guarded
from c5t.search.candidates.cli import main
from c5t.search.candidates.known import drop_known

FIXTURES = Path(__file__).parent / "fixtures"
FILES = {
    "arxiv": "arxiv.xml",
    "openalex": "openalex.json",
    "crossref": "crossref.json",
    "semantic_scholar": "semantic_scholar.json",
}
NOW = "2026-12-12T00:00:00Z"


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A library that goes around the guarded client must fail here, not reach the real API."""
    if "network" in request.keywords:
        return

    def refuse(*_args, **_kwargs):
        raise AssertionError("a test tried to open a real connection")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class Response:
    def __init__(self, body: bytes, url: str) -> None:
        self.body, self.url, self.closed = body, url, False

    def geturl(self) -> str:
        return self.url

    def read(self, n: int = -1) -> bytes:
        return self.body if n < 0 else self.body[:n]

    def close(self) -> None:
        self.closed = True


class Opener:
    """Answers with ``body``; ``final`` overrides the URL the response claims to come from."""

    def __init__(self, body: bytes, final: str | None = None) -> None:
        self.body, self.final, self.calls = body, final, []

    def __call__(self, request, timeout):
        self.calls.append((request, timeout))
        self.response = Response(self.body, self.final or request.full_url)
        return self.response


def run(name: str, body: bytes | None = None, **kw):
    opener = Opener(body if body is not None else (FIXTURES / FILES[name]).read_bytes())
    return ADAPTERS[name]("control barrier", opener=opener, now=NOW, **kw), opener


def test_arxiv_fixture() -> None:
    got, opener = run("arxiv", max_results=3)
    url = opener.calls[0][0].full_url
    assert urllib.parse.urlsplit(url).hostname == "export.arxiv.org"
    assert "search_query=control%20barrier" in url and opener.calls[0][1] == 30.0
    assert opener.response.closed
    first, old, third = got
    assert (first.source, first.source_id, first.arxiv_id) == ("arxiv", "2404.03647", "2404.03647")
    assert first.title == "Explicit Control Barrier Functions" and first.year == 2024
    assert first.authors == ("Ada Author", "Bob Builder") and first.doi == "10.1000/ecbf.2024"
    assert first.url == "https://arxiv.org/abs/2404.03647" and not first.unresolved
    assert old.source_id == "hep-th/9901001" and old.arxiv_id is None and old.unresolved
    assert third.rank == 3 and third.retrieved_at == NOW and third.metadata_source == "arxiv"


def test_openalex_fixture() -> None:
    got, opener = run("openalex")
    assert "per-page=10" in opener.calls[0][0].full_url
    first, second = got
    assert (first.source_id, first.doi, first.year) == ("W2741809807", "10.7717/peerj.4375", 2018)
    assert first.authors == ("Heather Piwowar", "Jason Priem")
    assert first.url == "https://doi.org/10.7717/PEERJ.4375"
    assert second.arxiv_id == "2504.16074" and second.url == "https://openalex.org/W3000000001"


def test_crossref_fixture() -> None:
    (only,), _ = run("crossref")  # the second item has no title and is dropped
    assert only.doi == only.source_id == "10.1109/tac.2016.2638961" and only.year == 2017
    assert only.authors == ("Aaron D. Ames", "CBF Consortium")
    assert only.url == "https://doi.org/10.1109/tac.2016.2638961"


def test_semantic_scholar_fixture() -> None:
    (first, second), opener = run("semantic_scholar")
    assert "fields=title,authors,year,externalIds" in opener.calls[0][0].full_url
    assert first.doi == "10.1000/s2.paper" and first.arxiv_id == "2404.03647"
    assert first.url.startswith("https://www.semanticscholar.org/paper/649def")
    assert second.unresolved and second.year is None
    assert run("semantic_scholar", b'{"total": 0, "offset": 0}')[0] == []


@pytest.mark.parametrize("name", sorted(FILES))
def test_redirect_to_other_host_refused(name: str) -> None:
    body = (FIXTURES / FILES[name]).read_bytes()
    opener = Opener(body, final="https://evil.example.com/works")
    with pytest.raises(AdapterError, match=r"evil\.example\.com"):
        ADAPTERS[name]("q", opener=opener)
    assert opener.response.closed


def test_redirect_hop_refused_before_following() -> None:
    guard = base.RedirectGuard(arxiv.HOSTS)
    with pytest.raises(AdapterError, match="not one of"):
        guard.redirect_request(None, None, 302, "Found", {}, "https://evil.example.com/x")
    with pytest.raises(AdapterError, match="not plain https"):
        guard.redirect_request(None, None, 302, "Found", {}, "http://export.arxiv.org/api/query")


@pytest.mark.parametrize("name", sorted(FILES))
def test_oversized_response_refused(name: str) -> None:
    body = (FIXTURES / FILES[name]).read_bytes()
    with pytest.raises(AdapterError, match="byte limit"):
        ADAPTERS[name]("q", opener=Opener(body), max_bytes=len(body) - 1)


def test_library_that_skips_the_guarded_client_is_refused() -> None:
    client = guarded.Guarded(arxiv.HOSTS, opener=None, timeout=1, max_bytes=1)
    skipped = pytest.raises(AdapterError, match="did not use the guarded client")
    with skipped, guarded.guarded_call("arxiv", client):
        pass


def test_guarded_client_only_gets() -> None:
    client = guarded.Guarded(arxiv.HOSTS, opener=None, timeout=1, max_bytes=1)
    with pytest.raises(AdapterError, match="POST"):
        asyncio.run(client.request("POST", "https://export.arxiv.org/api/query"))


@pytest.mark.parametrize("name", sorted(FILES))
def test_query_text_cannot_add_parameters(name: str) -> None:
    _, opener = run(name)
    calls = Opener((FIXTURES / FILES[name]).read_bytes())
    ADAPTERS[name]("a & b=c + d%41", opener=calls, now=NOW)

    def pairs(o: Opener) -> dict[str, str]:
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(o.calls[0][0].full_url).query))

    plain, tricky = pairs(opener), pairs(calls)
    assert len(calls.calls) == 1 and plain.keys() == tricky.keys()
    assert [v for k, v in tricky.items() if v != plain[k]] == ["a & b=c + d%41"]


def test_arxiv_doi_names_the_arxiv_id() -> None:
    hit = {"source_id": "W1", "title": "T", "doi": "https://doi.org/10.48550/arXiv.2404.03647"}
    (only,) = base.to_candidates([hit], "openalex", "q", 5, NOW)
    assert (only.doi, only.arxiv_id) == ("10.48550/arxiv.2404.03647", "2404.03647")


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pw@api.crossref.org/x",
        "https://api.crossref.org:8443/x",
        "ftp://api.crossref.org",
    ],
)
def test_check_url_refuses(url: str) -> None:
    with pytest.raises(AdapterError):
        base.check_url(url, frozenset({"api.crossref.org"}))


def test_transport_errors_fail_closed() -> None:
    def boom(request, timeout):
        raise TimeoutError

    with pytest.raises(AdapterError, match="could not reach"):
        ADAPTERS["crossref"]("q", opener=boom)


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("arxiv", b'<!DOCTYPE x [<!ENTITY a "b">]><feed/>'),
        ("arxiv", b"<not-xml"),
        ("arxiv", b"<rss/>"),
        (
            "arxiv",
            b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#x</id><summary>bad</summary></entry></feed>',
        ),
        ("openalex", b"{}"),
        ("crossref", b'{"message": {}}'),
        ("semantic_scholar", b"[]"),
        ("semantic_scholar", b"not json"),
    ],
)
def test_bad_bodies_fail_closed(name: str, body: bytes) -> None:
    with pytest.raises(AdapterError):
        run(name, body)


@pytest.mark.parametrize(("query", "limit"), [("", 5), ("x" * 501, 5), ("q", 0), ("q", 51)])
def test_query_limits(query: str, limit: int) -> None:
    with pytest.raises(AdapterError):
        ADAPTERS["openalex"](query, max_results=limit, opener=Opener(b"{}"))


SOURCES = """
[[source]]
id = "arxiv:2404.03647"
kind = "arxiv"
title = "Something else"
labels = []

[[source]]
id = "local-1"
kind = "local_tex"
title = "Safe sets for robots!"
labels = []

[[source]]
id = "doi:not-a-doi"
kind = "local_pdf"
title = ""
labels = []
"""


def test_drop_known_by_arxiv_doi_and_title(tmp_path: Path) -> None:
    sources = tmp_path / "sources.toml"
    sources.write_text(SOURCES, encoding="utf-8")
    got, _ = run("arxiv")
    left = drop_known(got, sources)
    assert [c.source_id for c in left] == ["hep-th/9901001"]  # by arXiv id and by title
    crossref, _ = run("crossref")
    sources.write_text('[[source]]\nid = "doi:10.1109/TAC.2016.2638961"\ntitle = "x"\n', "utf-8")
    assert drop_known(crossref, sources) == []


def test_drop_known_bad_file(tmp_path: Path) -> None:
    from c5t.search.candidates import CandidateError

    with pytest.raises(CandidateError):
        drop_known([], tmp_path / "missing.toml")
    (tmp_path / "bad.toml").write_text("source = 1\n", encoding="utf-8")
    with pytest.raises(CandidateError):
        drop_known([], tmp_path / "bad.toml")


def test_cli_adapter_writes_valid_toml(tmp_path: Path) -> None:
    out = tmp_path / "c.toml"
    argv = ["discover", "--adapter", "crossref", "--query", "cbf", "--out", str(out)]
    opener = Opener((FIXTURES / "crossref.json").read_bytes())
    assert main(argv, opener=opener) == 0
    assert parse_candidates(out)[0].doi == "10.1109/tac.2016.2638961"


def test_cli_known_drops_everything_writes_nothing(tmp_path: Path, capsys) -> None:
    sources = tmp_path / "sources.toml"
    sources.write_text('[[source]]\nid = "doi:10.1109/tac.2016.2638961"\ntitle = "x"\n', "utf-8")
    out = tmp_path / "c.toml"
    argv = ["discover", "--adapter", "crossref", "--query", "cbf", "--out", str(out)]
    opener = Opener((FIXTURES / "crossref.json").read_bytes())
    assert main([*argv, "--known", str(sources)], opener=opener) == 2
    assert not out.exists() and "no new candidates" in capsys.readouterr().err
    assert main([*argv, "--domains", "x.org"], opener=opener) == 2


def test_no_tcb_imports_in_subpackages() -> None:
    src = Path(__file__).resolve().parents[1] / "src" / "c5t.search.candidates"
    banned = (
        "c5t.verification.packs.common",
        "c5t.verification.packs.paper",
        "c5t.verification.packs.phys",
        "c5t.verification.packs.control",
        "c5t",
    )
    for path in src.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                mods = [node.module or ""]
            else:
                continue
            assert not [m for m in mods if m.split(".")[0] in banned], path


@pytest.mark.network
@pytest.mark.parametrize("name", sorted(FILES))
def test_live_adapter(name: str) -> None:  # only with -m network; never in the gate
    got = ADAPTERS[name]("control barrier functions", max_results=3)
    assert got and all(c.verified is False for c in got)
