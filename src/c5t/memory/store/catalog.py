"""The library map: each shelf's name words, size and notes, the same on every rebuild.

Shelves come from galaxy.py. A shelf is named by the words its notes use much more than the
other shelves' notes do (count on the shelf times log of how few shelves use the word), and
shelves are numbered by their first note id, so a rebuild of the same notes gives the same map.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from .galaxy import _DDL
from .store import MemoryStore
from .text import tokens

NAME_WORDS = 4
MIN_LEN = 4  # short words (li, cos, rad) say little about a shelf


def catalog(store: MemoryStore) -> dict[str, Any]:
    """Every shelf in id order with its name words and note ids (build the galaxy first)."""
    store.db.executescript(_DDL)
    rows = store.db.execute("SELECT id, shelf FROM galaxy_items ORDER BY id").fetchall()
    by_shelf: dict[int, list[str]] = {}
    for item_id, shelf in rows:
        by_shelf.setdefault(shelf, []).append(item_id)
    groups = sorted(by_shelf.values(), key=lambda ids: ids[0])
    words = [Counter(w for i in ids for w in _words(store, i)) for ids in groups]
    used_by = Counter(w for count in words for w in count)
    shelves = [
        {"shelf": n + 1, "name": _name(count, used_by, len(groups)), "notes": len(ids), "ids": ids}
        for n, (ids, count) in enumerate(zip(groups, words, strict=True))
    ]
    out: dict[str, Any] = {"shelves": shelves, "notes": len(rows)}
    if not rows:
        out["next"] = "no shelves yet: run c5t-memory galaxy first"
    return out


def to_markdown(cat: dict[str, Any], show: int = 5) -> str:
    """A short page: one line per shelf, its name words and its first few notes."""
    lines = [f"# Memory library map ({cat['notes']} notes, {len(cat['shelves'])} shelves)", ""]
    for s in cat["shelves"]:
        more = f" and {s['notes'] - show} more" if s["notes"] > show else ""
        first = ", ".join(s["ids"][:show])
        lines.append(f"- **Shelf {s['shelf']}, {' / '.join(s['name'])}:** {first}{more}")
    return "\n".join(lines) + "\n"


def _words(store: MemoryStore, item_id: str) -> set[str]:
    item = store.get(item_id)
    if item is None:
        return set()
    return {w for w in tokens(store.canon(item.text)) if w.isalpha() and len(w) >= MIN_LEN}


def _name(count: Counter[str], used_by: Counter[str], shelves: int) -> list[str]:
    def weight(word: str) -> float:
        return count[word] * math.log((1 + shelves) / used_by[word])

    shared = [w for w in count if count[w] >= 2] or list(count)  # words 2+ notes use, if any
    return sorted(shared, key=lambda w: (-weight(w), w))[:NAME_WORDS]
