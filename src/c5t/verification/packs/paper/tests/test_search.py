"""Search clients: parsing, validation and transport, all through a fake opener."""

from __future__ import annotations

import dataclasses
import http.client
import io
import json
import urllib.error
import urllib.request

import pytest

from c5t.verification.packs.paper.search import (
    ARXIV_HOSTS,
    MAX_RESPONSE_BYTES,
    SEARCH_TIMEOUT_SECONDS,
    Candidate,
    SearchError,
    _RedirectGuard,
    search_arxiv,
    search_semantic_scholar,
)

ARXIV_FINAL = "https://export.arxiv.org/api/query"
S2_FINAL = "https://api.semanticscholar.org/graph/v1/paper/search"

ARXIV_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <title>ArXiv Query</title>
  <entry>
    <id>http://arxiv.org/abs/2404.03647v1</id>
    <published>2024-04-04T17:00:00Z</published>
    <title>Capabilities of
      Large   Language Models</title>
    <summary>  First line
      second line.  </summary>
    <author><name> Ada  Lovelace </name></author>
    <author><name>Alan Turing</name></author>
    <link href="http://arxiv.org/abs/2404.03647v1" rel="alternate" type="text/html"/>
    <link title="pdf" href="http://arxiv.org/pdf/2404.03647v1" rel="related"/>
    <arxiv:doi>10.1000/xyz123</arxiv:doi>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/hep-th/9901001v2</id>
    <published>1999-01-01T00:00:00Z</published>
    <title>Old Style</title>
    <author><name>Emmy Noether</name></author>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2404.03647v1</id>
    <published>2024-04-04T17:00:00Z</published>
    <title>Duplicate</title>
  </entry>
</feed>
"""

S2_JSON = json.dumps(
    {
        "total": 3,
        "offset": 0,
        "data": [
            {
                "paperId": "abc123",
                "title": " Attention  Is All\nYou Need ",
                "authors": [{"authorId": "1", "name": "Ashish Vaswani"}, {"name": None}],
                "year": 2017,
                "abstract": "The dominant\n sequence models.",
                "externalIds": {"ArXiv": "1706.03762", "DOI": "10.5555/3295222"},
                "url": "https://www.semanticscholar.org/paper/abc123",
            },
            {"paperId": "def456", "title": "Bare", "externalIds": None},
            {"paperId": "abc123", "title": "Duplicate"},
        ],
    }
).encode()


class FakeResponse(io.BytesIO):
    def __init__(self, payload: bytes, final_url: str) -> None:
        super().__init__(payload)
        self.final_url = final_url
        self.reads: list[int] = []

    def geturl(self) -> str:
        return self.final_url

    def read(self, size: int | None = -1) -> bytes:
        self.reads.append(size if size is not None else -1)
        return super().read(size)


class FakeOpener:
    def __init__(self, payload: bytes = b"", final_url: str | None = None, error=None) -> None:
        self.payload = payload
        self.final_url = final_url
        self.error = error
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list[float] = []
        self.response: FakeResponse | None = None

    def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        self.response = FakeResponse(self.payload, self.final_url or request.full_url)
        return self.response


# --- arXiv -------------------------------------------------------------------


def test_arxiv_parses_normalizes_and_dedupes() -> None:
    opener = FakeOpener(ARXIV_XML)
    result = search_arxiv("llm capabilities", limit=10, opener=opener)
    assert [c.source_id for c in result] == ["2404.03647v1", "hep-th/9901001v2"]
    first, second = result
    assert first == Candidate(
        source="arxiv",
        source_id="2404.03647v1",
        title="Capabilities of Large Language Models",
        authors=["Ada Lovelace", "Alan Turing"],
        year=2024,
        abstract="First line second line.",
        url="https://arxiv.org/abs/2404.03647v1",
        doi="10.1000/xyz123",
        arxiv_id="2404.03647v1",
        raw_rank=1,
    )
    assert second.raw_rank == 2
    assert second.year == 1999
    assert second.abstract is None
    assert second.doi is None
    assert second.url == "https://arxiv.org/abs/hep-th/9901001v2"  # no alternate link
    assert opener.timeouts == [SEARCH_TIMEOUT_SECONDS]
    assert opener.requests[0].get_method() == "GET"


def test_arxiv_limit_truncates_and_is_sent() -> None:
    opener = FakeOpener(ARXIV_XML)
    result = search_arxiv("x", limit=1, opener=opener)
    assert [c.source_id for c in result] == ["2404.03647v1"]
    assert "max_results=1" in opener.requests[0].full_url
    assert "start=0" in opener.requests[0].full_url


def test_arxiv_query_encoded_once_with_percent20() -> None:
    opener = FakeOpener(ARXIV_XML)
    search_arxiv("ti:a b&c=d%20", limit=2, opener=opener)
    assert opener.requests[0].full_url == (
        "https://export.arxiv.org/api/query"
        "?search_query=ti%3Aa%20b%26c%3Dd%2520&start=0&max_results=2"
    )


def test_arxiv_malformed_xml_is_typed_error() -> None:
    with pytest.raises(SearchError, match="malformed arXiv XML"):
        search_arxiv("x", opener=FakeOpener(b"<feed><entry></feed>"))


def test_arxiv_non_atom_root_rejected() -> None:
    with pytest.raises(SearchError, match="not an Atom feed"):
        search_arxiv("x", opener=FakeOpener(b"<?xml version='1.0'?><rss/>"))


def test_arxiv_entity_declaration_rejected() -> None:
    bomb = b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY a "aaaa">]><f>&a;</f>'
    with pytest.raises(SearchError, match="DOCTYPE"):
        search_arxiv("x", opener=FakeOpener(bomb))


def test_arxiv_empty_feed_is_empty_list() -> None:
    feed = b'<feed xmlns="http://www.w3.org/2005/Atom"><title>q</title></feed>'
    assert search_arxiv("x", opener=FakeOpener(feed)) == []


@pytest.mark.parametrize(
    "bad_id", ["../x", "\uff12\uff14\uff10\uff14.\uff10\uff13\uff16\uff14\uff17"]
)
def test_arxiv_invalid_id_rejected(bad_id: str) -> None:
    feed = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        f"<id>http://arxiv.org/abs/{bad_id}</id><title>T</title>"
        "</entry></feed>"
    ).encode()
    with pytest.raises(SearchError, match="invalid arXiv id"):
        search_arxiv("x", opener=FakeOpener(feed))


def test_arxiv_api_error_entry_is_typed() -> None:
    feed = (
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        b"<id>http://arxiv.org/api/errors#bad_query</id>"
        b"<title>Error</title><summary>bad query</summary>"
        b"</entry></feed>"
    )
    with pytest.raises(SearchError, match="arXiv API error: bad query"):
        search_arxiv("x", opener=FakeOpener(feed))


# --- Semantic Scholar --------------------------------------------------------


def test_s2_parses_optional_fields_and_dedupes() -> None:
    opener = FakeOpener(S2_JSON)
    result = search_semantic_scholar("attention", opener=opener)
    assert [c.source_id for c in result] == ["abc123", "def456"]
    first, second = result
    assert first == Candidate(
        source="semantic_scholar",
        source_id="abc123",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year=2017,
        abstract="The dominant sequence models.",
        url="https://www.semanticscholar.org/paper/abc123",
        doi="10.5555/3295222",
        arxiv_id="1706.03762",
        raw_rank=1,
    )
    assert second == Candidate(
        source="semantic_scholar",
        source_id="def456",
        title="Bare",
        authors=[],
        year=None,
        abstract=None,
        url="https://www.semanticscholar.org/paper/def456",
        doi=None,
        arxiv_id=None,
        raw_rank=2,
    )


def test_s2_limit_and_exact_url() -> None:
    opener = FakeOpener(S2_JSON)
    result = search_semantic_scholar("a b", limit=1, opener=opener)
    assert [c.source_id for c in result] == ["abc123"]
    assert opener.requests[0].full_url == (
        "https://api.semanticscholar.org/graph/v1/paper/search"
        "?query=a%20b&limit=1&fields=title,authors,year,abstract,externalIds,url"
    )


def test_s2_zero_results_without_data_key() -> None:
    assert search_semantic_scholar("x", opener=FakeOpener(b'{"total": 0, "offset": 0}')) == []


def test_s2_invalid_arxiv_id_and_unsafe_url_are_dropped() -> None:
    payload = json.dumps(
        {
            "total": 1,
            "data": [
                {
                    "paperId": "p1",
                    "title": "T",
                    "externalIds": {"ArXiv": "1234"},
                    "url": "javascript:alert(1)",
                }
            ],
        }
    ).encode()
    [candidate] = search_semantic_scholar("x", opener=FakeOpener(payload))
    assert candidate.arxiv_id is None
    assert candidate.url == "https://www.semanticscholar.org/paper/p1"


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        (b"{not json", "malformed Semantic Scholar JSON"),
        (b"[1, 2]", "not a JSON object"),
        (b'{"total": 5}', "no 'data' list"),
        (b'{"data": [{"title": "t"}]}', "no paperId"),
        (b'{"data": [{"paperId": "p"}]}', "no title"),
        (b'{"data": ["str"]}', "not an object"),
    ],
)
def test_s2_malformed_is_typed_error(payload: bytes, match: str) -> None:
    with pytest.raises(SearchError, match=match):
        search_semantic_scholar("x", opener=FakeOpener(payload))


# --- validation: no network call --------------------------------------------


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
@pytest.mark.parametrize(
    ("query", "limit"),
    [("", 10), ("   ", 10), ("x" * 501, 10), ("q", 0), ("q", 51), ("q", True)],
)
def test_invalid_input_never_opens(search, query: str, limit: int) -> None:
    opener = FakeOpener(ARXIV_XML)
    with pytest.raises(SearchError):
        search(query, limit=limit, opener=opener)
    assert opener.requests == []


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
def test_limit_bounds_accepted(search) -> None:
    payload = ARXIV_XML if search is search_arxiv else S2_JSON
    search("x" * 500, limit=1, opener=FakeOpener(payload))
    search("q", limit=50, opener=FakeOpener(payload))


# --- body checks -------------------------------------------------------------


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
@pytest.mark.parametrize(
    ("payload", "match"),
    [
        (b"", "empty response"),
        (b"  \n ", "empty response"),
        (b"<!DOCTYPE html><html><body>blocked</body></html>", "HTML response"),
        (b"  <html><body>err</body></html>", "HTML response"),
    ],
)
def test_bad_bodies_rejected(search, payload: bytes, match: str) -> None:
    with pytest.raises(SearchError, match=match):
        search("x", opener=FakeOpener(payload))


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
def test_body_exactly_one_byte_over_limit_is_refused(search) -> None:
    opener = FakeOpener(b" " * (MAX_RESPONSE_BYTES + 1))
    with pytest.raises(SearchError, match="over 2097152 bytes"):
        search("x", opener=opener)


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
def test_oversized_body_stops_reading(search) -> None:
    opener = FakeOpener(b" " * (MAX_RESPONSE_BYTES + 10))
    with pytest.raises(SearchError, match="over 2097152 bytes"):
        search("x", opener=opener)
    assert opener.response is not None
    assert opener.response.closed
    assert -1 not in opener.response.reads  # always a bounded read
    assert sum(opener.response.reads) <= MAX_RESPONSE_BYTES + 1 + 64 * 1024


# --- transport ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("search", "final", "match"),
    [
        (search_arxiv, "http://export.arxiv.org/api/query", "not https"),
        (search_arxiv, "https://evil.example/api/query", "not in"),
        (search_arxiv, "https://api.semanticscholar.org/x", "not in"),
        (search_arxiv, "https://export.arxiv.org.evil.example/", "not in"),
        (search_arxiv, "https://user:pw@export.arxiv.org/api/query", "credentials"),
        (search_arxiv, "https://export.arxiv.org:8443/api/query", "port"),
        (search_semantic_scholar, "http://api.semanticscholar.org/x", "not https"),
        (search_semantic_scholar, "https://export.arxiv.org/api/query", "not in"),
        (search_semantic_scholar, "https://u@api.semanticscholar.org/x", "credentials"),
    ],
)
def test_final_url_must_stay_on_allowlist(search, final: str, match: str) -> None:
    payload = ARXIV_XML if search is search_arxiv else S2_JSON
    opener = FakeOpener(payload, final_url=final)
    with pytest.raises(SearchError, match=match):
        search("x", opener=opener)
    assert opener.response is not None
    assert opener.response.reads == []  # refused before reading the body
    assert opener.response.closed


def test_allowed_final_urls_pass() -> None:
    search_arxiv("x", opener=FakeOpener(ARXIV_XML, final_url="https://arxiv.org/api/query"))
    search_semantic_scholar("x", opener=FakeOpener(S2_JSON, final_url=S2_FINAL + "?a=b"))


def test_redirect_guard_refuses_off_host_and_allows_on_host() -> None:
    guard = _RedirectGuard(ARXIV_HOSTS)
    req = urllib.request.Request(ARXIV_FINAL)
    for bad in (
        "https://evil.example/x",
        "http://export.arxiv.org/x",
        "https://a:b@arxiv.org/x",
    ):
        with pytest.raises(SearchError):
            guard.redirect_request(req, None, 302, "Found", {}, bad)
    followed = guard.redirect_request(req, None, 302, "Found", {}, "https://arxiv.org/x")
    assert followed is not None
    assert followed.full_url == "https://arxiv.org/x"


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
def test_network_error_becomes_typed_error(search) -> None:
    opener = FakeOpener(error=urllib.error.URLError("no route"))
    with pytest.raises(SearchError, match=r"could not fetch .*URLError: <urlopen error no route>"):
        search("x", opener=opener)


class _IncompleteResponse(FakeResponse):
    def read(self, size: int | None = -1) -> bytes:
        raise http.client.IncompleteRead(b"partial")


class _IncompleteOpener:
    def open(self, request: urllib.request.Request, timeout: float) -> _IncompleteResponse:
        return _IncompleteResponse(b"", request.full_url)


@pytest.mark.parametrize("search", [search_arxiv, search_semantic_scholar])
def test_incomplete_read_becomes_typed_error(search) -> None:
    with pytest.raises(SearchError, match=r"could not read .*IncompleteRead"):
        search("x", opener=_IncompleteOpener())


# --- determinism -------------------------------------------------------------


def test_two_runs_identical_and_json_safe() -> None:
    runs = [
        (
            search_arxiv("q", opener=FakeOpener(ARXIV_XML)),
            search_semantic_scholar("q", opener=FakeOpener(S2_JSON)),
        )
        for _ in range(2)
    ]
    assert runs[0] == runs[1]
    dumped = [json.dumps([dataclasses.asdict(c) for c in a + s], sort_keys=True) for a, s in runs]
    assert dumped[0] == dumped[1]
    assert json.loads(dumped[0])[0]["authors"] == ["Ada Lovelace", "Alan Turing"]
