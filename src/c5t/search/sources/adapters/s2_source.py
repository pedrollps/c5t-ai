"""Semantic Scholar through semanticscholar (danielnsilva/semanticscholar, MIT).

Installed with the pack (the owner approved it on 2026-12-22). Not in the default source
list: ask for it with "sources": [..., "semantic_scholar"]. If the library is missing the
adapter reports SKIPPED with reason tool_missing.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..candidate import Candidate
from ..hosts import keep_link, require_api_host

NAME = "semantic_scholar"
LIBRARY = "semanticscholar"
BASE_URL = "https://api.semanticscholar.org"
_FIELDS = ["paperId", "title", "year", "authors", "externalIds", "venue", "url", "openAccessPdf"]

Fetch = Callable[[str, int], list[dict[str, Any]]]


def fetch_papers(query: str, limit: int) -> list[dict[str, Any]]:
    """Run the query and return the raw records of the first page only."""
    from semanticscholar import SemanticScholar

    require_api_host(BASE_URL)
    client = SemanticScholar(timeout=20, api_url=BASE_URL, retry=False)
    page = client.search_paper(query, limit=min(limit, 100), fields=_FIELDS)
    return [paper.raw_data for paper in page.items]


def to_candidate(paper: dict[str, Any]) -> Candidate | None:
    """Map one Semantic Scholar paper record."""
    title = paper.get("title")
    paper_id = paper.get("paperId")
    if not title or not paper_id:
        return None
    ids = paper.get("externalIds") or {}
    return Candidate(
        title=str(title),
        authors=[a["name"] for a in paper.get("authors") or [] if (a or {}).get("name")],
        year=paper.get("year"),
        doi=ids.get("DOI"),
        arxiv_id=ids.get("ArXiv"),
        s2_id=str(paper_id),
        venue=paper.get("venue") or None,
        url=keep_link(paper.get("url")),
        pdf_url=keep_link((paper.get("openAccessPdf") or {}).get("url")),
        found_by=[NAME],
    )


def search(query: str, limit: int, fetch: Fetch | None = None) -> list[Candidate]:
    raw = (fetch or fetch_papers)(query, limit)
    return [c for c in map(to_candidate, raw[:limit]) if c is not None]
