"""Read the identifiers of the locked sources in sources.toml.

The real schema of sources.toml lives on the PC (paper pack). Until that is checked,
this reader is tolerant: it walks every table and array of tables and takes any entry
that has a doi, an arxiv id or a title (+ year). Search only reads this file.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .candidate import normalize_arxiv_id, normalize_doi, title_key

_ARXIV_FIELDS = ("arxiv", "arxiv_id", "eprint")


def _entries(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if any(k in node for k in ("doi", "title", *_ARXIV_FIELDS)):
            yield node
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for item in node:
            yield from _entries(item)


def _keys_of(entry: dict[str, Any]) -> set[str]:
    keys = set()
    doi = normalize_doi(str(entry.get("doi") or ""))
    if doi:
        keys.add(f"doi:{doi}")
    for name in _ARXIV_FIELDS:
        arxiv_id = normalize_arxiv_id(str(entry.get(name) or ""))
        if arxiv_id:
            keys.add(f"arxiv:{arxiv_id}")
    tkey = title_key(str(entry.get("title") or ""))
    year = entry.get("year")
    if tkey and isinstance(year, int):
        keys.add(f"title:{tkey}|{year}")
    return keys


def locked_keys(path: Path | None) -> set[str]:
    """All match keys of the locked sources. A missing file means nothing is locked."""
    if path is None or not path.exists():
        return set()
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    keys: set[str] = set()
    for entry in _entries(data):
        keys |= _keys_of(entry)
    return keys
