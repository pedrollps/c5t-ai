"""Replay one session under several paging setups and score each: hit rate, tokens paged in.

Setups, from simplest up: plain retrieval each turn with nothing kept (fixed top-5, then
Adaptive-k), demand paging only (LRU, ARC, heat, heat with self-tuning), and the full pager
(search before the turn + heat with self-tuning, without and with prefetch). A hit is a page
the main model asks for that is already in L1. Same session and setup, same numbers.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from c5t.memory.store.store import MemoryStore

from .addresses import AddressTable
from .cache import L1Cache
from .policies import make
from .turn import Pager
from .workload import Turn


@dataclass(frozen=True)
class Setup:
    name: str
    policy: str = "heat"
    tune: bool = True
    pager: bool = True  # search before the turn
    adaptive: bool = True
    prefetch: bool = False
    keep: bool = True  # False: L1 is emptied every turn (plain retrieval, no cache)


SETUPS = (
    Setup("retrieval top-5, nothing kept", "lru", False, True, False, False, False),
    Setup("retrieval Adaptive-k, nothing kept", "lru", False, True, True, False, False),
    Setup("demand only, LRU", "lru", False, False),
    Setup("demand only, ARC", "arc", False, False),
    Setup("demand only, heat", "heat", False, False),
    Setup("demand only, heat + self-tuning", "heat", True, False),
    Setup("pager + LRU", "lru", False, True),
    Setup("pager + ARC", "arc", False, True),
    Setup("pager + heat", "heat", False, True),
    Setup("pager + heat + self-tuning", "heat", True, True),
    Setup("pager + heat + self-tuning + prefetch", "heat", True, True, True, True),
)


def run(store: MemoryStore, turns: list[Turn], setup: Setup, budget: int) -> dict[str, Any]:
    table = AddressTable(store)
    table.sync()
    ids = {p.item_id: p.vaddr for p in table.pages()}
    cache = L1Cache(budget, make(setup.policy, setup.tune))
    pager = Pager(store, cache, adaptive=setup.adaptive, prefetch=setup.prefetch)
    weight_changes, seen, first_ready = 0, set(), 0
    started = time.perf_counter()
    for t in turns:
        if not setup.keep:
            for vaddr in list(cache.resident):
                cache.drop(vaddr, pager.turn, "plain retrieval")
        pager.start(t.question, search=setup.pager)
        for note in (n for n in t.needs if n in ids):
            hit = pager.need(ids[note])
            first_ready += hit and note not in seen
            seen.add(note)
        weight_changes += len(pager.end()["weight_changes"])
    seconds = time.perf_counter() - started
    out = {"setup": setup.name, "budget": budget, **cache.stats.to_dict()}
    out["tokens_in_per_turn"] = round(cache.stats.tokens_in / len(turns), 1)
    out["weight_changes"] = weight_changes
    # first time a note is needed: only a search before the turn can have it ready
    out["first_use_ready"] = round(first_ready / len(seen), 4) if seen else 0.0
    out["ms_per_turn"] = round(1000 * seconds / len(turns), 2)
    return out
