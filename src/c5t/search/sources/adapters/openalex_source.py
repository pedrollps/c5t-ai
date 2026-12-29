"""OpenAlex through pyalex (J535D165/pyalex, MIT). Search only; nothing is downloaded."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from ..candidate import Candidate, normalize_arxiv_id
from ..hosts import keep_link, require_api_host

NAME = "openalex"
LIBRARY = "pyalex"
BASE_URL = "https://api.openalex.org"
MAILTO_ENV = "C5T_SEARCH_MAILTO"  # name of the env var only, never the address itself

Fetch = Callable[[str, int], list[dict[str, Any]]]


def fetch_works(query: str, limit: int) -> list[dict[str, Any]]:
    """Run the query with pyalex and return the raw work records."""
    import pyalex

    require_api_host(BASE_URL)
    pyalex.config.openalex_url = BASE_URL
    pyalex.config.max_retries = 2
    pyalex.config.email = os.environ.get(MAILTO_ENV) or None
    return list(pyalex.Works().search(query).get(per_page=min(limit, 200)))


def _arxiv_from_locations(work: dict[str, Any]) -> str | None:
    for loc in work.get("locations") or []:
        arxiv_id = normalize_arxiv_id((loc or {}).get("landing_page_url"))
        if arxiv_id:
            return arxiv_id
    return None


def _venue(work: dict[str, Any]) -> str | None:
    source = ((work.get("primary_location") or {}).get("source")) or {}
    return source.get("display_name")


def _short_id(work: dict[str, Any]) -> str | None:
    raw = str(work.get("id") or "")
    return raw.rsplit("/", 1)[-1] or None


def _authors(work: dict[str, Any]) -> list[str]:
    names = (
        ((a or {}).get("author") or {}).get("display_name") for a in work.get("authorships") or []
    )
    return [name for name in names if name]


def _pdf_link(work: dict[str, Any]) -> str | None:
    return keep_link((work.get("best_oa_location") or {}).get("pdf_url"))


def to_candidate(work: dict[str, Any]) -> Candidate | None:
    """Map one OpenAlex work."""
    title = work.get("display_name") or work.get("title")
    short_id = _short_id(work)
    if not title or not short_id:
        return None
    return Candidate(
        title=str(title),
        authors=_authors(work),
        year=work.get("publication_year"),
        doi=work.get("doi"),
        arxiv_id=_arxiv_from_locations(work),
        openalex_id=short_id,
        venue=_venue(work),
        url=keep_link(f"https://openalex.org/{short_id}"),
        pdf_url=_pdf_link(work),
        found_by=[NAME],
    )


def search(query: str, limit: int, fetch: Fetch | None = None) -> list[Candidate]:
    raw = (fetch or fetch_works)(query, limit)
    return [c for c in map(to_candidate, raw[:limit]) if c is not None]
