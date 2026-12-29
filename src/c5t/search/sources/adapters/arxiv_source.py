"""arXiv through arxiv.py (lukasschwab/arxiv.py, MIT)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..candidate import Candidate, normalize_arxiv_id
from ..hosts import require_api_host

NAME = "arxiv"
LIBRARY = "arxiv"

Fetch = Callable[[str, int], list[Any]]


def fetch_results(query: str, limit: int) -> list[Any]:
    """Run the query with arxiv.py. arxiv.py waits 3 s between pages, as arXiv asks."""
    import arxiv

    client = arxiv.Client(page_size=min(limit, 100), delay_seconds=3.0, num_retries=2)
    require_api_host(client.query_url_format)
    search = arxiv.Search(query=query, max_results=limit)
    return list(client.results(search))


def to_candidate(result: Any) -> Candidate | None:
    """Map one arxiv.Result. Links are rebuilt as https from the id."""
    arxiv_id = normalize_arxiv_id(result.entry_id)
    title = (result.title or "").strip()
    if not arxiv_id or not title:
        return None
    published = getattr(result, "published", None)
    return Candidate(
        title=title,
        authors=[author.name for author in result.authors],
        year=published.year if published else None,
        doi=result.doi,
        arxiv_id=arxiv_id,
        venue=result.journal_ref or "arXiv",
        url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
        found_by=[NAME],
    )


def search(query: str, limit: int, fetch: Fetch | None = None) -> list[Candidate]:
    raw = (fetch or fetch_results)(query, limit)
    return [c for c in map(to_candidate, raw[:limit]) if c is not None]
