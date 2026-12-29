"""Saves a pager between commands and loads it back, so each plan-stage turn continues the last.

The working context (which pages are in L1, which are pinned, since when, the counts), the heat
policy (visits, last use, recently evicted pages and the tuned weights), the co-use counts and
the turn number go into one JSON file. Only the heat policy is kept this way (the default);
the page table itself lives in the memory store, so a note that changed in between is dropped
from L1 at the next turn like in one long session.
"""

from __future__ import annotations

import json
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path
from typing import Any

from c5t.core.replace import replace
from c5t.memory.store.store import MemoryStore

from .cache import L1Cache, Stats
from .policies import Heat
from .prefetch import CoAccess
from .router import Model, StandIn
from .tuning import Weights
from .turn import Pager

VERSION = 1


def _ints(d: dict[str, Any]) -> dict[int, Any]:
    return {int(k): v for k, v in d.items()}


def dump(pager: Pager) -> dict[str, Any]:
    cache, heat = pager.cache, pager.cache.policy
    if not isinstance(heat, Heat):
        raise ValueError("only the heat policy is kept between commands")
    stats = vars(cache.stats) | {"hits_by_source": dict(cache.stats.hits_by_source)}
    return {
        "version": VERSION,
        "turn": pager.turn,
        "cache": {
            "budget": cache.budget,
            "pin_share": cache.pin_share,
            "resident": cache.resident,
            "source": cache.source,
            "pinned": sorted(cache.pinned),
            "since": cache.since,
            "turn": cache.turn,
            "stats": stats,
        },
        "heat": {
            "visits": heat.visits,
            "last": heat.last,
            "gone": list(heat.gone.items()),
            "weights": vars(heat.tuner.weights),
            "tune": heat.tune,
        },
        "coaccess": {str(a): dict(c) for a, c in pager.coaccess.pairs.items()},
    }


def _heat(data: dict[str, Any]) -> Heat:
    heat = Heat(tune=bool(data.get("tune", True)))
    heat.visits = _ints(data["visits"])
    heat.last = _ints(data["last"])
    heat.gone = OrderedDict((int(k), v) for k, v in data["gone"])
    heat.tuner.weights = Weights(**data["weights"])
    return heat


def _cache(data: dict[str, Any], heat: Heat) -> L1Cache:
    cache = L1Cache(int(data["budget"]), heat, pin_share=float(data["pin_share"]))
    cache.resident = _ints(data["resident"])
    cache.source = _ints(data["source"])
    cache.pinned = set(data["pinned"])
    cache.since = _ints(data["since"])
    cache.turn = int(data["turn"])
    stats = dict(data["stats"])
    stats["hits_by_source"] = Counter(stats.get("hits_by_source", {}))
    cache.stats = Stats(**stats)
    return cache


def load(store: MemoryStore, data: dict[str, Any], model: Model | None = None) -> Pager:
    if data.get("version") != VERSION:
        raise ValueError(f"pager state version {data.get('version')!r}, expected {VERSION}")
    cache = _cache(data["cache"], _heat(data["heat"]))
    pairs = defaultdict(Counter, {int(a): Counter(_ints(c)) for a, c in data["coaccess"].items()})
    pager = Pager(store, cache, model=model or StandIn(), coaccess=CoAccess(pairs=pairs))
    pager.turn = int(data["turn"])
    return pager


def read(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text("utf-8")) if path.is_file() else None


def write(path: Path, pager: Pager) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(dump(pager), sort_keys=True), "utf-8")
    replace(tmp, path)
