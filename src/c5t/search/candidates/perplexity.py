"""Perplexity Search API discovery adapter (docs: POST https://api.perplexity.ai/search).

Request: ``{"query": str, "max_results": 1..20}``; response: ``{"id", "results": [
{"title", "url", "snippet", "date"?, "last_updated"?}]}``. There is no model and no
generated answer. Only ``title``/``url``/``date`` are used; ``snippet`` is inert text and is
never read into a candidate. DOI/arXiv ids come from the returned URL by regex only.

Fails closed: any problem raises :class:`DiscoveryError` and the caller writes nothing.
The API key comes from the environment only and is scrubbed from every message.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .candidates import Candidate, CandidateError, dedupe, validate_candidates

__all__ = ["DiscoveryError", "Transport", "discover", "extract_ids", "urllib_transport"]

ENDPOINT = "https://api.perplexity.ai/search"
KEY_ENV = "PERPLEXITY_API_KEY"
TIMEOUT_S = 30.0
MAX_RESULTS = 20
MAX_ATTEMPTS = 3  # request cap: first try + 2 retries

# (url, headers, body, timeout) -> (status, raw body). Raise TimeoutError on timeout.
Transport = Callable[[str, Mapping[str, str], bytes, float], tuple[int, bytes]]
_ARXIV = re.compile(r"/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$", re.IGNORECASE)
_DOI = re.compile(r"10\.\d{4,9}/[^\s?#&]+")


class DiscoveryError(RuntimeError):
    """Discovery failed; nothing may be written."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: urllib would copy ``Authorization`` to any new host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the 3xx then surfaces as HTTPError and fails closed


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:
    parts = urllib.parse.urlsplit(url)
    if url != ENDPOINT and not (parts.scheme == "http" and parts.hostname == "127.0.0.1"):
        raise DiscoveryError("refusing an unexpected search endpoint")
    request = urllib.request.Request(  # noqa: S310 - fixed endpoint or local test server
        url, data=body, headers=dict(headers), method="POST"
    )
    try:
        with _OPENER.open(request, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, b""
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise TimeoutError from exc
        raise


def _default_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
    return Path(base) / "c5t-candidates" if base else Path.home() / ".cache" / "c5t-candidates"


def extract_ids(url: str) -> tuple[str | None, str | None]:
    """Return ``(doi, arxiv_id)`` found in a URL; either may be None."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in {"arxiv.org", "www.arxiv.org"}:
        match = _ARXIV.search(parts.path)
        if match:
            return None, match.group(1)
    match = _DOI.search(urllib.parse.unquote(parts.path))
    if match:
        return match.group(0).rstrip(".,;)").lower(), None
    return None, None


def _request(body: bytes, key: str, transport: Transport, sleep: Callable[[float], None]) -> bytes:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for attempt in range(MAX_ATTEMPTS):
        try:
            status, raw = transport(ENDPOINT, headers, body, TIMEOUT_S)
        except TimeoutError as exc:
            raise DiscoveryError("perplexity request timed out") from exc
        except Exception as exc:  # transport detail may echo headers; keep only the type
            raise DiscoveryError(f"perplexity request failed: {type(exc).__name__}") from None
        if status == 200:
            return raw
        if status in (401, 403):
            raise DiscoveryError(f"perplexity refused the key (HTTP {status})")
        if (status == 429 or 500 <= status < 600) and attempt < MAX_ATTEMPTS - 1:
            sleep(2.0**attempt)
            continue
        raise DiscoveryError(f"perplexity returned HTTP {status}")
    raise DiscoveryError("perplexity retries exhausted")  # pragma: no cover


def _parse(raw: bytes) -> list[object]:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise DiscoveryError("perplexity returned invalid JSON") from exc
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise DiscoveryError("perplexity response has no results list")
    return results


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ch.isprintable()).strip()


def _candidate(item: object, rank: int, query: str, now: str) -> Candidate | None:
    if not isinstance(item, dict):
        return None
    url, title = item.get("url"), item.get("title")
    if not isinstance(url, str) or not isinstance(title, str) or not url.startswith("https://"):
        return None
    date = item.get("date")
    year = int(date[:4]) if isinstance(date, str) and re.match(r"\d{4}-\d\d-\d\d$", date) else None
    doi, arxiv_id = extract_ids(url)
    common = {
        "title": _clean(title),
        "year": year,
        "url": url,
        "rank": rank,
        "query": query,
        "retrieved_at": now,
        "metadata_source": "perplexity",
    }
    try:
        if arxiv_id:
            return Candidate("arxiv", arxiv_id, arxiv_id=arxiv_id, **common)
        if doi:
            return Candidate("doi", doi, doi=doi, **common)
    except CandidateError:
        pass  # regex hit that is not a valid id: treat the URL as plain web
    return Candidate("web", url, unresolved=True, **common)


def _cached_results(
    cache_dir: Path | None,
    body: bytes,
    key: str,
    transport: Transport,
    sleep: Callable[[float], None],
) -> list[object]:
    cache = (cache_dir or _default_cache_dir()) / f"{hashlib.sha256(body).hexdigest()}.json"
    try:
        raw = cache.read_bytes()
        results = _parse(raw)
    except (OSError, DiscoveryError):
        raw = _request(body, key, transport, sleep)
        results = _parse(raw)
        try:  # cache only a parseable raw response; it never contains the key
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, cache)
        except OSError:
            pass  # cache is best effort
    return results


def _matches_domain(url: str, wanted: tuple[str, ...]) -> bool:
    host = urllib.parse.urlsplit(url).hostname or ""
    return any(host == domain or host.endswith("." + domain) for domain in wanted)


def _matching_candidates(
    results: list[object], query: str, now: str | None, domains: Sequence[str]
) -> list[Candidate]:
    stamp = now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = [c for i, item in enumerate(results, 1) if (c := _candidate(item, i, query, stamp))]
    # shortcut: domain filter is client-side (the saved docs list no domain request field)
    wanted = tuple(d.lower().lstrip(".") for d in domains)
    if wanted:
        found = [c for c in found if _matches_domain(c.url, wanted)]
    return found


def discover(
    query: str,
    *,
    max_results: int = 10,
    domains: Sequence[str] = (),
    transport: Transport = urllib_transport,
    cache_dir: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: str | None = None,
) -> list[Candidate]:
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise DiscoveryError(f"{KEY_ENV} is not set")
    if not query.strip():
        raise DiscoveryError("query must not be empty")
    if not 1 <= max_results <= MAX_RESULTS:
        raise DiscoveryError(f"max must be 1..{MAX_RESULTS}")
    body = json.dumps({"query": query, "max_results": max_results}, sort_keys=True).encode()
    results = _cached_results(cache_dir, body, key, transport, sleep)
    found = _matching_candidates(results, query, now, domains)
    found = [c for c in found if key not in json.dumps(asdict(c))]  # never emit the key
    found = dedupe(found)[:max_results]
    if not found:
        raise DiscoveryError("perplexity returned no valid results")
    try:
        validate_candidates(found)
    except CandidateError as exc:
        raise DiscoveryError(f"invalid candidate: {exc}") from exc
    return found
