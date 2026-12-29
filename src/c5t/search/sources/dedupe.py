"""Merge duplicate candidates and drop the ones already locked in sources.toml."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import fields, replace

from .candidate import Candidate

_SCALAR_FIELDS = tuple(f.name for f in fields(Candidate) if f.name not in ("authors", "found_by"))


def _merge_two(first: Candidate, second: Candidate) -> Candidate:
    """Keep the first non-empty value of each field; union the sources that found it."""
    updates: dict[str, object] = {}
    for name in _SCALAR_FIELDS:
        if getattr(first, name) in (None, "") and getattr(second, name) not in (None, ""):
            updates[name] = getattr(second, name)
    if not first.authors and second.authors:
        updates["authors"] = list(second.authors)
    found_by = list(first.found_by)
    found_by += [name for name in second.found_by if name not in found_by]
    updates["found_by"] = found_by
    return replace(first, **updates)


def merge_duplicates(candidates: Iterable[Candidate]) -> list[Candidate]:
    """Merge candidates that share any identifier. Output is sorted by key."""
    groups: list[Candidate] = []
    for cand in candidates:
        keys = cand.match_keys()
        hits = [i for i, group in enumerate(groups) if group.match_keys() & keys]
        merged = cand
        for index in reversed(hits):
            merged = _merge_two(groups.pop(index), merged)
        groups.append(merged)
    return sorted(groups, key=lambda c: c.key)


def drop_locked(
    candidates: Iterable[Candidate], locked_keys: set[str]
) -> tuple[list[Candidate], list[Candidate]]:
    """Split into (new, already locked). A candidate is locked if any key matches."""
    new: list[Candidate] = []
    locked: list[Candidate] = []
    for cand in candidates:
        (locked if cand.match_keys() & locked_keys else new).append(cand)
    return new, locked
