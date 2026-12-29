"""Deterministic search clients for arXiv and Semantic Scholar.

Two plain functions, :func:`search_arxiv` and :func:`search_semantic_scholar`,
turn a query into a list of :class:`Candidate` in API order. No cache, no retry,
no global state: the same response bytes always give the same candidates.

The transport is an explicit seam: ``opener`` is anything with
``urllib.request.OpenerDirector.open(request, timeout=...)`` semantics. Tests pass
a fake; production leaves it ``None`` and gets a real opener whose redirect
handler refuses to follow a redirect off the host allowlist. Whatever opener is
used, the response's final URL (``geturl()``) must still be ``https``,
credential-free and on an allowed host, and the body is read in bounded chunks.

Query encoding: the query is URL-encoded exactly once with
:func:`urllib.parse.quote` (``safe=""``), so a space becomes ``%20``, never ``+``.
"""

from __future__ import annotations

import http.client
import json
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from .eprint import _ARXIV_ID

__all__ = [
    "ARXIV_API_URL",
    "ARXIV_HOSTS",
    "MAX_LIMIT",
    "MAX_QUERY_CHARS",
    "MAX_RESPONSE_BYTES",
    "S2_API_URL",
    "S2_FIELDS",
    "S2_HOSTS",
    "SEARCH_TIMEOUT_SECONDS",
    "Candidate",
    "SearchError",
    "search_arxiv",
    "search_semantic_scholar",
]

ARXIV_API_URL = "https://export.arxiv.org/api/query"
S2_API_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,authors,year,abstract,externalIds,url"

ARXIV_HOSTS = frozenset({"arxiv.org", "export.arxiv.org"})
S2_HOSTS = frozenset({"api.semanticscholar.org"})

SEARCH_TIMEOUT_SECONDS = 30.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_QUERY_CHARS = 500
MAX_LIMIT = 50

_READ_CHUNK = 64 * 1024
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"
_ABS_MARKER = "/abs/"


class SearchError(ValueError):
    """A search request was invalid, refused, or its response was unusable."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """One search hit, JSON-safe via :func:`dataclasses.asdict`.

    ``raw_rank`` is the 1-based position in the API response before dedupe.
    """

    source: str
    source_id: str
    title: str
    authors: list[str]
    year: int | None
    abstract: str | None
    url: str
    doi: str | None
    arxiv_id: str | None
    raw_rank: int


def _norm(text: str | None) -> str | None:
    """Collapse whitespace runs to one space; empty becomes ``None``."""
    if text is None:
        return None
    collapsed = " ".join(text.split())
    return collapsed or None


def _validate(query: str, limit: int) -> None:
    if not isinstance(query, str) or not query.strip():
        raise SearchError("query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise SearchError(f"query is {len(query)} chars, over the {MAX_QUERY_CHARS}-char limit")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise SearchError(f"limit must be an int in 1..{MAX_LIMIT}, got {limit!r}")


def _check_url(url: str, hosts: frozenset[str]) -> None:
    """Refuse a URL that is not https, carries credentials, or leaves ``hosts``."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise SearchError(f"refusing {url!r}: not https")
    if parsed.username is not None or parsed.password is not None:
        raise SearchError(f"refusing {url!r}: carries credentials")
    host = (parsed.hostname or "").lower()
    if host not in hosts:
        raise SearchError(f"refusing {url!r}: host {host!r} not in {sorted(hosts)}")
    if parsed.port not in (None, 443):
        raise SearchError(f"refusing {url!r}: port {parsed.port} is not 443")


class _RedirectGuard(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only when its target passes :func:`_check_url`."""

    def __init__(self, hosts: frozenset[str]) -> None:
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        _check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_final_url(response, url, hosts):
    geturl: Callable[[], str] | None = getattr(response, "geturl", None)
    final = geturl() if callable(geturl) else None
    if not isinstance(final, str) or not final:
        raise SearchError(f"could not verify the origin of {url}: no final URL")
    _check_url(final, hosts)


def _bounded_chunks(response, url):
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(min(_READ_CHUNK, MAX_RESPONSE_BYTES - total + 1))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise SearchError(f"response from {url} is over {MAX_RESPONSE_BYTES} bytes")
    return chunks


def _fetch(url: str, hosts: frozenset[str], opener: object | None) -> bytes:
    """GET ``url`` through ``opener`` and return the bounded, non-HTML body."""
    _check_url(url, hosts)
    if opener is None:
        opener = urllib.request.build_opener(_RedirectGuard(hosts))
    request = urllib.request.Request(url, method="GET")  # noqa: S310 - HTTPS host and port checked above
    try:
        response = opener.open(request, timeout=SEARCH_TIMEOUT_SECONDS)  # type: ignore[attr-defined]
    except (OSError, http.client.HTTPException) as exc:
        raise SearchError(f"could not fetch {url}: {type(exc).__name__}: {exc}") from exc
    try:
        _validate_final_url(response, url, hosts)
        chunks = _bounded_chunks(response, url)
    except (OSError, http.client.HTTPException) as exc:
        raise SearchError(f"could not read {url}: {type(exc).__name__}: {exc}") from exc
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    body = b"".join(chunks)
    if not body.strip():
        raise SearchError(f"empty response from {url}")
    head = body.lstrip()[:256].lower()
    if head.startswith((b"<!doctype html", b"<html")):
        raise SearchError(f"HTML response from {url}, expected API data")
    return body


def _arxiv_id(entry_id: str) -> str:
    """``http://arxiv.org/abs/2404.03647v1`` -> ``2404.03647v1`` (version kept)."""
    if _ABS_MARKER not in entry_id:
        raise SearchError(f"arXiv entry id {entry_id!r} has no /abs/ part")
    found = entry_id.split(_ABS_MARKER, 1)[1].strip()
    if not found:
        raise SearchError(f"arXiv entry id {entry_id!r} is empty after /abs/")
    if not _ARXIV_ID.fullmatch(found):
        raise SearchError(f"invalid arXiv id: {found!r}")
    return found


def _atom_feed(body):
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise SearchError("arXiv response declares a DOCTYPE/ENTITY; refusing to parse")
    try:
        root = ET.fromstring(body, forbid_dtd=True)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise SearchError(f"malformed arXiv XML: {exc}") from exc
    if root.tag != f"{_ATOM}feed":
        raise SearchError(f"arXiv response root is {root.tag!r}, not an Atom feed")

    for entry in root.findall(f"{_ATOM}entry"):
        entry_id = entry.findtext(f"{_ATOM}id") or ""
        if "/api/errors" in entry_id:
            summary = _norm(entry.findtext(f"{_ATOM}summary")) or entry_id
            raise SearchError(f"arXiv API error: {summary}")
    return root


def _append_arxiv(entry, source_id, title, rank, out):
    published = (entry.findtext(f"{_ATOM}published") or "").strip()
    year = int(published[:4]) if published[:4].isdigit() else None
    url = f"https://arxiv.org/abs/{source_id}"
    authors = [
        name
        for author in entry.findall(f"{_ATOM}author")
        if (name := _norm(author.findtext(f"{_ATOM}name"))) is not None
    ]
    out.append(
        Candidate(
            source="arxiv",
            source_id=source_id,
            title=title,
            authors=authors,
            year=year,
            abstract=_norm(entry.findtext(f"{_ATOM}summary")),
            url=url,
            doi=_norm(entry.findtext(f"{_ARXIV_NS}doi")),
            arxiv_id=source_id,
            raw_rank=rank,
        )
    )


def search_arxiv(query: str, *, limit: int = 10, opener: object | None = None) -> list[Candidate]:
    """Search the arXiv Atom API; return up to ``limit`` candidates in API order."""
    _validate(query, limit)
    params = urllib.parse.urlencode(
        {"search_query": query, "start": 0, "max_results": limit},
        quote_via=urllib.parse.quote,
        safe="",
    )
    body = _fetch(f"{ARXIV_API_URL}?{params}", ARXIV_HOSTS, opener)
    # Entities are how an XML bomb expands; a real Atom feed never declares any.
    root = _atom_feed(body)

    out: list[Candidate] = []
    seen: set[str] = set()
    for rank, entry in enumerate(root.findall(f"{_ATOM}entry"), start=1):
        source_id = _arxiv_id(entry.findtext(f"{_ATOM}id") or "")
        title = _norm(entry.findtext(f"{_ATOM}title"))
        if title is None:
            raise SearchError(f"arXiv entry {source_id!r} has no title")
        if source_id in seen:
            continue
        seen.add(source_id)
        _append_arxiv(entry, source_id, title, rank, out)
        if len(out) == limit:
            break
    return out


def _opt_str(value: object) -> str | None:
    return _norm(value) if isinstance(value, str) else None


def _safe_url(value: object, hosts: frozenset[str], fallback: str) -> str:
    """Use an API-provided URL only when it passes the same URL checks; else fallback."""
    candidate = _opt_str(value)
    if candidate is None:
        return fallback
    try:
        _check_url(candidate, hosts)
    except SearchError:
        return fallback
    return candidate


def _semantic_results(body):
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SearchError(f"malformed Semantic Scholar JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SearchError("Semantic Scholar response is not a JSON object")
    data = payload.get("data")
    if data is None and payload.get("total") == 0:
        return []  # S2 omits "data" entirely when nothing matched.
    if not isinstance(data, list):
        raise SearchError("Semantic Scholar response has no 'data' list")
    return data


def _semantic_identity(item, rank):
    if not isinstance(item, dict):
        raise SearchError(f"Semantic Scholar result #{rank} is not an object")
    paper_id = item.get("paperId")
    if not isinstance(paper_id, str) or not paper_id.strip():
        raise SearchError(f"Semantic Scholar result #{rank} has no paperId")
    title = _opt_str(item.get("title"))
    if title is None:
        raise SearchError(f"Semantic Scholar result {paper_id!r} has no title")
    return paper_id, title


def _semantic_links(item, paper_id):
    year = item.get("year")
    if isinstance(year, bool) or not isinstance(year, int):
        year = None
    ext = item.get("externalIds")
    ext = ext if isinstance(ext, dict) else {}
    arxiv_id = _opt_str(ext.get("ArXiv"))
    if arxiv_id is not None and not _ARXIV_ID.fullmatch(arxiv_id):
        arxiv_id = None
    url = _safe_url(item.get("url"), S2_HOSTS, f"https://www.semanticscholar.org/paper/{paper_id}")
    return year, ext, arxiv_id, url


def _semantic_authors(item):
    raw_authors = item.get("authors")
    authors = [
        name
        for author in (raw_authors if isinstance(raw_authors, list) else [])
        if isinstance(author, dict) and (name := _opt_str(author.get("name"))) is not None
    ]
    return authors


def search_semantic_scholar(
    query: str, *, limit: int = 10, opener: object | None = None
) -> list[Candidate]:
    """Search the Semantic Scholar Graph API; return up to ``limit`` candidates."""
    _validate(query, limit)
    params = urllib.parse.urlencode(
        {"query": query, "limit": limit, "fields": S2_FIELDS},
        quote_via=urllib.parse.quote,
        safe=",",
    )
    body = _fetch(f"{S2_API_URL}?{params}", S2_HOSTS, opener)
    data = _semantic_results(body)

    out: list[Candidate] = []
    seen: set[str] = set()
    for rank, item in enumerate(data, start=1):
        paper_id, title = _semantic_identity(item, rank)
        if paper_id in seen:
            continue
        seen.add(paper_id)
        year, ext, arxiv_id, url = _semantic_links(item, paper_id)
        authors = _semantic_authors(item)
        out.append(
            Candidate(
                source="semantic_scholar",
                source_id=paper_id,
                title=title,
                authors=authors,
                year=year,
                abstract=_opt_str(item.get("abstract")),
                url=url,
                doi=_opt_str(ext.get("DOI")),
                arxiv_id=arxiv_id,
                raw_rank=rank,
            )
        )
        if len(out) == limit:
            break
    return out
