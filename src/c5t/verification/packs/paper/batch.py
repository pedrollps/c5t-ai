"""Batch identifier lists for ``c5t-paper fetch --from`` (the c5t-candidates handoff).

Two list shapes, both offline to parse: plain text (one id per line, ``#``
comments and blank lines ignored) and TOML ``[[papers]]`` tables, each with
exactly one of ``id`` / ``doi`` / ``arxiv``. Parsing is all-or-nothing and
deterministic: the first problem in file order is reported, nothing is fetched.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass

from .eprint import _ARXIV_ID

_DOI = re.compile(r"^10\.\d{4,9}/\S+$", re.ASCII)
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(r"^arxiv:", re.IGNORECASE)
_KEYS = ("id", "doi", "arxiv")


class ListError(ValueError):
    """The list is malformed, empty or has a duplicate."""


@dataclass(frozen=True)
class Entry:
    kind: str  # "arxiv" or "doi"
    value: str  # normalized: arXiv id as written, DOI lowercased

    @property
    def source_id(self) -> str:
        return f"{self.kind}:{self.value}"


def _normalize(raw: str, kind: str | None, where: str) -> Entry:
    text = raw.strip()
    if kind in (None, "arxiv"):
        arxiv = _ARXIV_PREFIX.sub("", text)
        if _ARXIV_ID.match(arxiv):
            return Entry("arxiv", arxiv)
    if kind in (None, "doi"):
        doi = _DOI_PREFIX.sub("", text)
        if _DOI.match(doi):
            return Entry("doi", doi.lower())
    raise ListError(f"{where}: {raw!r} is not a valid {kind or 'DOI or arXiv'} identifier")


def _from_text(text: str) -> list[tuple[str, Entry]]:
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            where = f"line {number}"
            found.append((where, _normalize(stripped, None, where)))
    return found


def _skip_candidate(item, where, skipped, skip_unresolved):
    label = f"{item.get('source')}:{item.get('source_id')}"
    if not skip_unresolved:
        raise ListError(
            f"{where}: {label} is unresolved (no arXiv id or DOI); "
            "resolve it first or use --skip-unresolved"
        )
    if skipped is not None:
        skipped.append(f"{where} {label}")


def _source_ids(item):
    return [(k, item.get(k)) for k in ("arxiv_id", "doi") if item.get(k) not in (None, "")]


def _from_candidates(
    items: object, skipped: list[str] | None, skip_unresolved: bool
) -> list[tuple[str, Entry]]:
    """Entries from a Search ``candidates`` document; title/url/etc. are untrusted and ignored.

    A candidate with neither an arXiv id nor a DOI (web, unresolved) is refused, or
    skipped (and reported through ``skipped``) only when ``skip_unresolved`` is set.
    """
    if not isinstance(items, list) or not all(isinstance(c, dict) for c in items):
        raise ListError("candidates must be a list of tables")
    found = []
    for number, item in enumerate(items, start=1):
        where = f"candidates[{number}]"
        ids = _source_ids(item)
        if item.get("unresolved") is True or not ids:
            _skip_candidate(item, where, skipped, skip_unresolved)
            continue
        kind, value = ids[0]  # arXiv first: it is the only kind that ingests a source
        if not isinstance(value, str):
            raise ListError(f"{where}: {kind} must be a string")
        found.append((where, _normalize(value, "arxiv" if kind == "arxiv_id" else "doi", where)))
    return found


def _append_paper(table, number, found):
    where = f"papers[{number}]"
    given = [key for key in table if key in _KEYS]
    extra = sorted(set(table) - set(_KEYS))
    if len(given) != 1 or extra:
        raise ListError(f"{where}: give exactly one of id, doi, arxiv and nothing else")
    value = table[given[0]]
    if not isinstance(value, str):
        raise ListError(f"{where}: {given[0]} must be a string")
    found.append((where, _normalize(value, None if given[0] == "id" else given[0], where)))


def _from_toml(
    text: str, skipped: list[str] | None = None, skip_unresolved: bool = False
) -> list[tuple[str, Entry]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ListError(f"invalid TOML: {exc}") from exc
    if "candidates" in data:
        if "papers" in data:
            raise ListError("give either [[candidates]] or [[papers]], not both")
        return _from_candidates(data["candidates"], skipped, skip_unresolved)
    tables = data.get("papers")
    if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
        raise ListError("TOML list needs [[papers]] tables")
    found = []
    for number, table in enumerate(tables, start=1):
        _append_paper(table, number, found)
    return found


def _from_json(
    text: str, skipped: list[str] | None, skip_unresolved: bool
) -> list[tuple[str, Entry]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ListError(f"invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("candidates")
    return _from_candidates(data, skipped, skip_unresolved)


def parse_list(
    text: str,
    *,
    toml: bool,
    json_doc: bool = False,
    skipped: list[str] | None = None,
    skip_unresolved: bool = False,
) -> list[Entry]:
    """Parse and dedupe a list; raise :class:`ListError` on any problem."""
    if json_doc:
        found = _from_json(text, skipped, skip_unresolved)
    else:
        found = _from_toml(text, skipped, skip_unresolved) if toml else _from_text(text)
    if not found:
        raise ListError("the list has no entries")
    seen: dict[Entry, str] = {}
    for where, entry in found:
        if entry in seen:
            raise ListError(f"{where}: duplicate of {seen[entry]} ({entry.source_id})")
        seen[entry] = where
    return [entry for _, entry in found]
