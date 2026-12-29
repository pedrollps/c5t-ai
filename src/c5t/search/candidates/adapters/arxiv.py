"""arXiv adapter through arxiv.py (docs: https://info.arxiv.org/help/api/user-manual.html).

``GET https://export.arxiv.org/api/query?search_query=<q>&start=0&max_results=<n>`` returns
an Atom feed; each ``entry`` has ``id`` (``http://arxiv.org/abs/<id>v<n>``), ``title``,
``published``, ``author/name`` and optionally ``arxiv:doi``. An API error is an entry whose
``id`` contains ``/api/errors``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from ..candidates import Candidate
from .base import (
    MAX_BYTES,
    TIMEOUT_S,
    AdapterError,
    Opener,
    check_query,
    clean,
    to_candidates,
)
from .guarded import Guarded, guarded_call

if TYPE_CHECKING:
    from arxiv import Result

NAME = "arxiv"
HOSTS = frozenset({"export.arxiv.org"})
_ATOM = "{http://www.w3.org/2005/Atom}"
_SAFE_ID = re.compile(r"^[A-Za-z0-9./-]+$")  # new (2404.03647) and old (hep-th/9901001) ids


def _hit(result: Result) -> dict[str, object]:
    raw = result.entry_id.rpartition("/abs/")[2].strip()
    arxiv_id = re.sub(r"v\d+$", "", raw) if _SAFE_ID.match(raw) else ""
    return {
        "source_id": arxiv_id,
        "arxiv_id": arxiv_id,  # old-style ids fail validation and leave the hit unresolved
        "title": result.title,
        "authors": [author.name for author in result.authors],
        "year": result.published.year,
        "doi": result.doi,
        "url": f"https://arxiv.org/abs/{arxiv_id}",
    }


def check_feed(body: bytes) -> None:
    """Refuse what arxiv.py only logs: entities, malformed XML, another format, an API error."""
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise AdapterError("arxiv response declares a DOCTYPE/ENTITY; refusing to parse")
    try:
        root = ET.fromstring(body, forbid_dtd=True)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise AdapterError(f"arxiv returned malformed XML: {exc}") from exc
    if root.tag != f"{_ATOM}feed":
        raise AdapterError("arxiv response is not an Atom feed")
    for entry in root.findall(f"{_ATOM}entry"):
        if "/api/errors" in (entry.findtext(f"{_ATOM}id") or ""):
            raise AdapterError(f"arxiv API error: {clean(entry.findtext(f'{_ATOM}summary'))}")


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
    import arxiv

    client = Guarded(HOSTS, opener=opener, timeout=timeout, max_bytes=max_bytes, check=check_feed)
    with guarded_call(NAME, client):
        api = arxiv.Client(page_size=max_results, num_retries=0)
        api._session = client
        results = list(api.results(arxiv.Search(query=query, max_results=max_results)))
    return to_candidates(map(_hit, results), NAME, query, max_results, now)
