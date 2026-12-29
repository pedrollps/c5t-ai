"""OpenAlex works-search adapter through pyalex (docs: https://docs.openalex.org/api-entities/works).

``GET https://api.openalex.org/works?search=<q>&per-page=<n>`` returns ``{"meta": {...},
"results": [{"id": "https://openalex.org/W..", "display_name", "publication_year",
"doi": "https://doi.org/..", "authorships": [{"author": {"display_name"}}],
"locations": [{"landing_page_url"}]}]}``. The arXiv id comes from an arxiv.org landing page.
"""

from __future__ import annotations

import re

from ..candidates import Candidate
from .base import (
    MAX_BYTES,
    TIMEOUT_S,
    Opener,
    check_query,
    clean,
    field,
    items,
    to_candidates,
)
from .guarded import Guarded, guarded_call

NAME = "openalex"
HOSTS = frozenset({"api.openalex.org"})
_WORK = re.compile(r"^https://openalex\.org/(W\d+)$")


def _arxiv(item: object) -> str | None:
    for location in items(field(item, "locations")):
        url = field(location, "landing_page_url")
        if isinstance(url, str) and re.match(r"^https?://(www\.)?arxiv\.org/abs/", url):
            return url  # normalize_arxiv accepts the URL form
    return None


def _hit(item: object) -> dict[str, object]:
    match = _WORK.match(clean(field(item, "id")))
    work = match.group(1) if match else ""
    doi = field(item, "doi")
    return {
        "source_id": work,
        "title": field(item, "display_name") or field(item, "title"),
        "authors": [
            field(field(a, "author"), "display_name") for a in items(field(item, "authorships"))
        ],
        "year": field(item, "publication_year"),
        "doi": doi,
        "arxiv_id": _arxiv(item),
        "url": doi if isinstance(doi, str) else f"https://openalex.org/{work}",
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
    import pyalex

    client = Guarded(HOSTS, opener=opener, timeout=timeout, max_bytes=max_bytes)
    with guarded_call(NAME, client):
        works = pyalex.Works().search(query)
        works._add_params("per-page", max_results)
        found = works._get_from_url(works.url, session=client)  # get() takes no session
        if not isinstance(found, list):
            raise TypeError("the answer has no results list")
    return to_candidates(map(_hit, found), NAME, query, max_results, now)
