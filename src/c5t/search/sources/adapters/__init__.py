"""Search adapters, one per source. Each turns a library's results into Candidates.

Every adapter module has:
  NAME           the source name used in config, input JSON and found_by
  LIBRARY        the import name of the library it wraps
  search(query, limit, fetch=None) -> list[Candidate]
                 fetch is injectable so tests never touch the network
  to_candidate(raw) -> Candidate | None
                 pure mapping from one library result
"""

from __future__ import annotations

import importlib.util
from types import ModuleType

from . import arxiv_source, crossref_source, openalex_source, s2_source

ADAPTERS: dict[str, ModuleType] = {
    module.NAME: module for module in (arxiv_source, crossref_source, openalex_source, s2_source)
}

DEFAULT_SOURCES = ("arxiv", "crossref", "openalex")


def library_installed(name: str) -> bool:
    """True when the library behind the adapter can be imported."""
    return importlib.util.find_spec(ADAPTERS[name].LIBRARY) is not None
