"""Shared plumbing for the scholarly-API adapters: one fetch path, one record shape.

Every adapter GETs one fixed https host, refuses a redirect hop or final URL off that host,
reads at most ``max_bytes`` and turns hits into Candidate,
the record the Paper already consumes (title, authors, year, doi, arxiv_id, url, source).
Any problem raises :class:`AdapterError`; the caller writes nothing.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime

from ..candidates import (
    Candidate,
    CandidateError,
    dedupe,
    normalize_arxiv,
    normalize_doi,
    validate_candidates,
)

TIMEOUT_S = 30.0
MAX_BYTES = 2 * 1024 * 1024
MAX_RESULTS = 50
MAX_QUERY_CHARS = 500
USER_AGENT = "c5t-candidates/0.1"
_ARXIV_DOI = "10.48550/arxiv."

# urlopen-like: opener(request, timeout=...) -> response with read(n), geturl(), close()
Opener = Callable[..., object]


class AdapterError(RuntimeError):
    """A search adapter failed; nothing may be written."""


def check_url(url: str, hosts: frozenset[str]) -> None:
    """Refuse a URL that is not plain https on one of ``hosts``."""
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = -1
    if (
        parts.scheme.lower() != "https"
        or parts.username
        or parts.password
        or port not in (None, 443)
    ):
        raise AdapterError(f"refusing {url!r}: not plain https")
    host = (parts.hostname or "").lower()
    if host not in hosts:
        raise AdapterError(f"refusing {url!r}: host {host!r} is not one of {sorted(hosts)}")


class RedirectGuard(urllib.request.HTTPRedirectHandler):
    """Check every redirect hop before urllib follows it."""

    def __init__(self, hosts: frozenset[str]) -> None:
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(
    url: str,
    hosts: frozenset[str],
    *,
    opener: Opener | None = None,
    timeout: float = TIMEOUT_S,
    max_bytes: int = MAX_BYTES,
) -> bytes:
    """GET ``url``; the final URL must still be on ``hosts`` and the body within ``max_bytes``."""
    check_url(url, hosts)
    open_url = opener or urllib.request.build_opener(RedirectGuard(hosts)).open
    request = urllib.request.Request(  # noqa: S310 - check_url enforces HTTPS and host allowlist
        url, headers={"User-Agent": USER_AGENT}
    )
    try:
        response = open_url(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise AdapterError(f"{url} answered HTTP {exc.code}") from exc
    except (OSError, http.client.HTTPException) as exc:  # URLError, timeouts
        raise AdapterError(f"could not reach {url}: {type(exc).__name__}") from exc
    try:
        geturl = getattr(response, "geturl", None)
        check_url(geturl() if callable(geturl) else "", hosts)  # an injected opener may follow
        body = response.read(max_bytes + 1)  # type: ignore[attr-defined]
    except (OSError, http.client.HTTPException) as exc:
        raise AdapterError(f"could not read {url}: {type(exc).__name__}") from exc
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    if len(body) > max_bytes:
        raise AdapterError(f"response from {url} is over the {max_bytes}-byte limit")
    return body


def check_query(query: str, max_results: int) -> None:
    if not query.strip() or len(query) > MAX_QUERY_CHARS:
        raise AdapterError(f"query must be 1..{MAX_QUERY_CHARS} characters")
    if not 1 <= max_results <= MAX_RESULTS:
        raise AdapterError(f"max must be 1..{MAX_RESULTS}")


def load_json(body: bytes, name: str) -> dict[str, object]:
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise AdapterError(f"{name} returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise AdapterError(f"{name} response is not a JSON object")
    return data


def field(obj: object, key: str) -> object:
    """``obj[key]`` when ``obj`` is a JSON object, else None (API data is untrusted)."""
    return obj.get(key) if isinstance(obj, dict) else None


def items(obj: object) -> list[object]:
    return obj if isinstance(obj, list) else []


def clean(value: object) -> str:
    """Printable text with whitespace collapsed; anything that is not a string is ''."""
    if not isinstance(value, str):
        return ""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())


def year_of(value: object) -> int | None:
    if isinstance(value, str) and value[:4].isdigit():
        value = int(value[:4])
    ok = isinstance(value, int) and not isinstance(value, bool) and 1000 <= value <= 9999
    return value if ok else None  # type: ignore[return-value]


def _valid(normalize: Callable[[str], str], value: object) -> str | None:
    try:
        return normalize(value) if isinstance(value, str) and value.strip() else None
    except CandidateError:
        return None  # an API id we cannot validate is dropped, not trusted


def _https_url(value: object) -> str:
    return value if isinstance(value, str) and value.startswith("https://") else ""


def _identifiers(hit: Mapping[str, object]) -> tuple[str | None, str | None]:
    doi = _valid(normalize_doi, hit.get("doi"))
    arxiv_id = _valid(normalize_arxiv, hit.get("arxiv_id"))
    if doi and not arxiv_id and doi.startswith(_ARXIV_DOI):  # arXiv's own DOI names the id
        arxiv_id = _valid(normalize_arxiv, doi.removeprefix(_ARXIV_DOI))
    return doi, arxiv_id


def to_candidates(
    hits: Iterable[Mapping[str, object]], name: str, query: str, max_results: int, now: str | None
) -> list[Candidate]:
    """Normalize raw hits (keys: source_id, title, authors, year, doi, arxiv_id, url)."""
    stamp = now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = []
    for rank, hit in enumerate(hits, 1):
        title, source_id, url = clean(hit.get("title")), clean(hit.get("source_id")), hit.get("url")
        if not title or not source_id:
            continue
        doi, arxiv_id = _identifiers(hit)
        found.append(
            Candidate(
                name,
                source_id,
                doi=doi,
                arxiv_id=arxiv_id,
                title=title,
                authors=tuple(a for a in map(clean, items(hit.get("authors"))) if a),
                year=year_of(hit.get("year")),
                url=_https_url(url),
                rank=rank,
                query=query,
                retrieved_at=stamp,
                metadata_source=name,
                unresolved=not (doi or arxiv_id),
            )
        )
    found = dedupe(found)[:max_results]
    try:
        validate_candidates(found)
    except CandidateError as exc:
        raise AdapterError(f"{name}: invalid candidate: {exc}") from exc
    return found
