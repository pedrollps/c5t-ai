"""Crossref works-search adapter through habanero (docs: https://api.crossref.org/swagger-ui/index.html).

``GET https://api.crossref.org/works?query=<q>&rows=<n>`` returns ``{"status": "ok",
"message": {"items": [{"DOI", "title": [str], "author": [{"given", "family"} | {"name"}],
"issued": {"date-parts": [[year, ...]]}}]}}``. The URL is rebuilt as ``https://doi.org/<DOI>``.
"""

from __future__ import annotations

import urllib.parse

from ..candidates import Candidate
from .base import (
    MAX_BYTES,
    TIMEOUT_S,
    AdapterError,
    Opener,
    check_query,
    clean,
    field,
    items,
    to_candidates,
)
from .guarded import Guarded, guarded_call, swapped

NAME = "crossref"
HOSTS = frozenset({"api.crossref.org"})


def _author(author: object) -> str:
    parts = (clean(field(author, "given")), clean(field(author, "family")))
    return " ".join(p for p in parts if p) or clean(field(author, "name"))


def _year(item: object) -> object:
    for key in ("issued", "published", "published-print", "published-online"):
        parts = items(field(field(item, key), "date-parts"))
        first = items(parts[0]) if parts else []
        if first:
            return first[0]
    return None


def _hit(item: object) -> dict[str, object]:
    doi = clean(field(item, "DOI")).lower()
    titles = items(field(item, "title"))
    return {
        "source_id": doi,
        "title": titles[0] if titles else None,
        "authors": [_author(a) for a in items(field(item, "author"))],
        "year": _year(item),
        "doi": doi,
        "url": f"https://doi.org/{urllib.parse.quote(doi, safe='/')}" if doi else "",
    }


def search(
    query: str,
    *,
    max_results: int = 10,
    opener: Opener | None = None,
    timeout: float = TIMEOUT_S,
    max_bytes: int = MAX_BYTES,
    now: str | None = None,
) -> list[Candidate]:
    check_query(query, max_results)
    import habanero
    import httpx2

    client = Guarded(HOSTS, opener=opener, timeout=timeout, max_bytes=max_bytes)
    # habanero calls the module function httpx2.get, so there is no session to replace
    with guarded_call(NAME, client), swapped(httpx2, "get", client.get):
        reply = habanero.Crossref().works(query=query, limit=max_results)
    found = field(field(reply, "message"), "items")
    if not isinstance(found, list):
        raise AdapterError("crossref response has no message.items list")
    return to_candidates(map(_hit, found), NAME, query, max_results, now)
