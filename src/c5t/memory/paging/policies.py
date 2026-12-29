"""Which unpinned page leaves the working context when room is needed: LRU, ARC or heat.

- LRU: the page used longest ago (the plain baseline).
- ARC (Megiddo and Modha, FAST 2003): two lists, seen once (T1) and seen twice or more (T2),
  with ghost lists of evicted addresses that move the target size of T1. Pages here differ in
  size, so the cache frees tokens and ARC only picks the order; the lists count pages.
- Heat (MemoryOS, arXiv 2506.06326): heat = w_visits*visits + w_recency*exp(-age/mu), lowest
  heat leaves. MemoryOS also adds the segment's size; a page has none, so that term is left
  out. Age is counted in turns, not seconds, so a replay is exact. The weights self-tune
  (tuning.py) when a recently evicted page faults again.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Protocol

from .tuning import Tuner


class Policy(Protocol):
    name: str

    def fault(self, vaddr: int, turn: int) -> None: ...
    def admitted(self, vaddr: int, turn: int, used: bool) -> None: ...
    def hit(self, vaddr: int, turn: int) -> None: ...
    def victim(self, candidates: list[int], incoming: int, turn: int) -> int: ...
    def evicted(self, vaddr: int, turn: int) -> None: ...


@dataclass
class LRU:
    name: str = "lru"
    last: dict[int, int] = field(default_factory=dict)

    def fault(self, vaddr: int, turn: int) -> None:
        return None

    def admitted(self, vaddr: int, turn: int, used: bool) -> None:
        self.last[vaddr] = turn

    def hit(self, vaddr: int, turn: int) -> None:
        self.last[vaddr] = turn

    def victim(self, candidates: list[int], incoming: int, turn: int) -> int:
        return min(candidates, key=lambda v: (self.last.get(v, -1), v))

    def evicted(self, vaddr: int, turn: int) -> None:
        self.last.pop(vaddr, None)


@dataclass
class ARC:
    name: str = "arc"
    t1: OrderedDict[int, None] = field(default_factory=OrderedDict)
    t2: OrderedDict[int, None] = field(default_factory=OrderedDict)
    b1: OrderedDict[int, None] = field(default_factory=OrderedDict)
    b2: OrderedDict[int, None] = field(default_factory=OrderedDict)
    p: float = 0.0
    c: int = 1  # pages the cache has held at most: ARC's cache size

    def fault(self, vaddr: int, turn: int) -> None:
        if vaddr in self.b1:
            self.p = min(self.c, self.p + max(len(self.b2) / len(self.b1), 1))
        elif vaddr in self.b2:
            self.p = max(0.0, self.p - max(len(self.b1) / len(self.b2), 1))

    def admitted(self, vaddr: int, turn: int, used: bool) -> None:
        seen = vaddr in self.b1 or vaddr in self.b2
        self.b1.pop(vaddr, None)
        self.b2.pop(vaddr, None)
        (self.t2 if seen else self.t1)[vaddr] = None
        self.c = max(self.c, len(self.t1) + len(self.t2))
        for ghost in (self.b1, self.b2):
            while len(ghost) > self.c:
                ghost.popitem(last=False)

    def hit(self, vaddr: int, turn: int) -> None:
        self.t1.pop(vaddr, None)
        self.t2.pop(vaddr, None)
        self.t2[vaddr] = None

    def victim(self, candidates: list[int], incoming: int, turn: int) -> int:
        """ARC's REPLACE: the oldest of T1 while T1 is over its target p, else the oldest of T2."""
        allowed = set(candidates)
        t1 = [v for v in self.t1 if v in allowed]
        t2 = [v for v in self.t2 if v in allowed]
        if t1 and (not t2 or self._t1_over(incoming)):
            return t1[0]
        return t2[0] if t2 else min(candidates)

    def _t1_over(self, incoming: int) -> bool:
        return len(self.t1) > self.p or (incoming in self.b2 and len(self.t1) == self.p)

    def evicted(self, vaddr: int, turn: int) -> None:
        if vaddr in self.t1:
            del self.t1[vaddr]
            self.b1[vaddr] = None
        elif vaddr in self.t2:
            del self.t2[vaddr]
            self.b2[vaddr] = None


@dataclass
class Heat:
    name: str = "heat"
    tuner: Tuner = field(default_factory=Tuner)
    tune: bool = True
    mu: float = 20.0  # turns for recency to fall to 1/e
    ghosts: int = 64  # recently evicted addresses remembered for refault checks
    visits: dict[int, int] = field(default_factory=dict)
    last: dict[int, int] = field(default_factory=dict)
    gone: OrderedDict[int, int] = field(default_factory=OrderedDict)  # vaddr -> visits then

    def score(self, vaddr: int, turn: int) -> float:
        w = self.tuner.weights
        age = turn - self.last.get(vaddr, turn)
        return w.visits * self.visits.get(vaddr, 0) + w.recency * math.exp(-age / self.mu)

    def fault(self, vaddr: int, turn: int) -> None:
        if vaddr in self.gone:
            visits = self.gone.pop(vaddr)
            self.visits[vaddr] = visits  # it comes back with what it had earned
            if self.tune:
                self.tuner.refault(vaddr, visits, turn)

    def admitted(self, vaddr: int, turn: int, used: bool) -> None:
        self.last[vaddr] = turn
        if used:  # copied in because the main model asked: that is a visit
            self.visits[vaddr] = self.visits.get(vaddr, 0) + 1

    def hit(self, vaddr: int, turn: int) -> None:
        self.visits[vaddr] = self.visits.get(vaddr, 0) + 1
        self.last[vaddr] = turn

    def victim(self, candidates: list[int], incoming: int, turn: int) -> int:
        return min(candidates, key=lambda v: (self.score(v, turn), self.last.get(v, -1), v))

    def evicted(self, vaddr: int, turn: int) -> None:
        self.gone[vaddr] = self.visits.pop(vaddr, 0)
        self.last.pop(vaddr, None)
        while len(self.gone) > self.ghosts:
            self.gone.popitem(last=False)


def make(name: str, tune: bool = True) -> Policy:
    if name == "lru":
        return LRU()
    if name == "arc":
        return ARC()
    if name == "heat":
        return Heat(tune=tune)
    raise ValueError(f"unknown eviction policy {name!r} (lru, arc, heat)")
