"""Semantic Scholar paper-search adapter through semanticscholar (docs: https://api.semanticscholar.org/api-docs/graph).

``GET https://api.semanticscholar.org/graph/v1/paper/search?query=<q>&limit=<n>&fields=..``
returns ``{"total", "offset", "data": [{"paperId", "title", "year", "authors": [{"name"}],
"externalIds": {"DOI", "ArXiv"}}]}``; ``data`` is absent when nothing matched. No API key is
sent (the unauthenticated tier); the URL is rebuilt from ``paperId``, never taken from the API.
"""

from __future__ import annotations

import re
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
    load_json,
    to_candidates,
)
from .guarded import Guarded, guarded_call, swapped

NAME = "semantic_scholar"
HOSTS = frozenset({"api.semanticscholar.org"})
FIELDS = ("title", "authors", "year", "externalIds")
_PAPER_ID = re.compile(r"^[0-9A-Za-z]+$")


def _hit(item: object) -> dict[str, object]:
    paper = clean(field(item, "paperId"))
    paper = paper if _PAPER_ID.match(paper) else ""
    ext = field(item, "externalIds")
    return {
        "source_id": paper,
        "title": field(item, "title"),
        "authors": [field(a, "name") for a in items(field(item, "authors"))],
        "year": field(item, "year"),
        "doi": field(ext, "DOI"),
        "arxiv_id": field(ext, "ArXiv"),
        "url": f"https://www.semanticscholar.org/paper/{paper}",
    }


def _check(body: bytes) -> None:
    """The library reads a missing or malformed ``data`` as "no results"; refuse it instead."""
    payload = load_json(body, NAME)
    if payload.get("total") != 0 and not isinstance(payload.get("data"), list):
        raise AdapterError("semantic_scholar response has no data list")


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
    import httpx
    import semanticscholar

    client = Guarded(HOSTS, opener=opener, timeout=timeout, max_bytes=max_bytes, check=_check)
    with guarded_call(NAME, client), swapped(httpx, "AsyncClient", lambda: client):
        page = semanticscholar.SemanticScholar(retry=False).search_paper(
            urllib.parse.quote(query),  # the library pastes it into the URL as it is
            limit=max_results,
            fields=list(FIELDS),
        )
        found = [paper.raw_data for paper in page.items]
    return to_candidates(map(_hit, found), NAME, query, max_results, now)
