"""Crossref through habanero (sckott/habanero, MIT). Search only; nothing is downloaded."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from ..candidate import Candidate
from ..hosts import require_api_host

NAME = "crossref"
LIBRARY = "habanero"
BASE_URL = "https://api.crossref.org"
MAILTO_ENV = "C5T_SEARCH_MAILTO"  # name of the env var only, never the address itself
_SELECT = [
    "DOI",
    "title",
    "author",
    "issued",
    "published-print",
    "published-online",
    "container-title",
    "type",
]

Fetch = Callable[[str, int], list[dict[str, Any]]]


def fetch_items(query: str, limit: int) -> list[dict[str, Any]]:
    """Run the query with habanero and return the raw work items."""
    from habanero import Crossref

    require_api_host(BASE_URL)
    client = Crossref(base_url=BASE_URL, mailto=os.environ.get(MAILTO_ENV) or None, timeout=20)
    reply = client.works(query=query, limit=limit, select=_SELECT)
    return list(reply.get("message", {}).get("items", []))


def _year(item: dict[str, Any]) -> int | None:
    for name in ("issued", "published", "published-print", "published-online"):
        parts = (item.get(name) or {}).get("date-parts") or [[None]]
        if parts and parts[0] and isinstance(parts[0][0], int):
            return parts[0][0]
    return None


def _author(entry: dict[str, Any]) -> str:
    if entry.get("name"):
        return str(entry["name"])
    return " ".join(p for p in (entry.get("given"), entry.get("family")) if p)


def _first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return str(values[0])
    return values if isinstance(values, str) else None


def to_candidate(item: dict[str, Any]) -> Candidate | None:
    """Map one Crossref work item."""
    title = _first(item.get("title"))
    doi = item.get("DOI")
    if not title or not doi:
        return None
    cand = Candidate(
        title=title,
        authors=[a for a in map(_author, item.get("author") or []) if a],
        year=_year(item),
        doi=doi,
        venue=_first(item.get("container-title")),
        found_by=[NAME],
    )
    if cand.doi:
        cand.url = f"https://doi.org/{cand.doi}"
    return cand


def search(query: str, limit: int, fetch: Fetch | None = None) -> list[Candidate]:
    raw = (fetch or fetch_items)(query, limit)
    return [c for c in map(to_candidate, raw[:limit]) if c is not None]
