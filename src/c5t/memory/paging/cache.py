"""The working context (L1) as a page cache: a token budget, pinned slots, hits and faults.

A page is in L1 or it isn't. The main model asks for a page by address (MemGPT-style, the
model calls memory itself): in L1 it's a hit, otherwise a fault, and the page is copied in from
the store, evicting unpinned pages the policy picks until it fits. Pinned pages (system rules,
the active task's invariants, the sanity-check state, locked requirements, the open receipt)
are never evicted, and together they may use at most pin_share of the budget, so pins can't
starve the rest. A page copied in this turn isn't evicted to make room for the pager's later,
lower-ranked results in the same turn (they are skipped instead); only the main model's own
fault may push one out. Prefetched pages only fill free room; they never evict anything.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .policies import Policy


class PinError(ValueError):
    """A pin would push pinned pages past their share of the budget."""


@dataclass
class Stats:
    hits: int = 0
    faults: int = 0
    evictions: int = 0
    page_ins: int = 0
    tokens_in: int = 0
    hits_by_source: Counter[str] = field(default_factory=Counter)

    @property
    def hit_rate(self) -> float:
        asked = self.hits + self.faults
        return round(self.hits / asked, 4) if asked else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "hits": self.hits,
            "faults": self.faults,
            "hit_rate": self.hit_rate,
            "evictions": self.evictions,
            "page_ins": self.page_ins,
            "tokens_in": self.tokens_in,
            "hits_by_source": dict(sorted(self.hits_by_source.items())),
        }


@dataclass
class L1Cache:
    budget: int
    policy: Policy
    pin_share: float = 0.25
    resident: dict[int, int] = field(default_factory=dict)  # vaddr -> tokens
    source: dict[int, str] = field(default_factory=dict)  # how it got in: pin/pager/prefetch/fault
    pinned: set[int] = field(default_factory=set)
    fresh: set[int] = field(default_factory=set)  # chosen this turn: kept for this turn
    since: dict[int, int] = field(default_factory=dict)  # vaddr -> turn it was copied in
    turn: int = 0
    stats: Stats = field(default_factory=Stats)
    events: list[dict[str, Any]] = field(default_factory=list)  # this turn's page-ins/outs

    @property
    def used(self) -> int:
        return sum(self.resident.values())

    def pinned_tokens(self) -> int:
        return sum(self.resident[v] for v in self.pinned)

    def pin(self, vaddr: int, tokens: int, turn: int) -> None:
        if vaddr in self.pinned:
            return
        if self.pinned_tokens() + tokens > self.pin_share * self.budget:
            raise PinError(f"pinning p{vaddr:06d} would pass {self.pin_share:.0%} of L1")
        self.page_in(vaddr, tokens, turn, "pin")
        self.pinned.add(vaddr)

    def access(self, vaddr: int, tokens: int, turn: int) -> bool:
        """The main model asks for a page. True on a hit; on a fault the page is copied in."""
        self._new_turn(turn)
        if vaddr in self.resident:
            self.stats.hits += 1
            self.stats.hits_by_source[self.source.get(vaddr, "?")] += 1
            self.policy.hit(vaddr, turn)
            return True
        self.stats.faults += 1
        self.page_in(vaddr, tokens, turn, "fault")
        return False

    def page_in(self, vaddr: int, tokens: int, turn: int, why: str) -> bool:
        """Copy a page in, evicting unpinned pages until it fits. False if it can't fit."""
        self._new_turn(turn)
        if vaddr in self.resident:
            self.fresh.add(vaddr)  # chosen again this turn: kept for this turn too
            return True
        movable = self._movable(why)
        if tokens > self.budget - self.used + sum(self.resident[v] for v in movable):
            self.events.append({"turn": turn, "page": vaddr, "in": False, "why": "no room"})
            return False
        self.policy.fault(vaddr, turn)
        while self.used + tokens > self.budget:
            self._evict(vaddr, turn, self._movable(why))
        self._admit(vaddr, tokens, turn, why)
        return True

    def _movable(self, why: str) -> list[int]:
        """Pages that may leave: never pinned ones; this turn's only for the model's own fault."""
        keep = self.pinned if why in ("fault", "pin") else self.pinned | self.fresh
        return sorted(v for v in self.resident if v not in keep)

    def _new_turn(self, turn: int) -> None:
        if turn != self.turn:
            self.turn, self.fresh = turn, set()

    def prefetch(self, vaddr: int, tokens: int, turn: int) -> bool:
        """Copy a page in only if it fits in free room (no eviction)."""
        self._new_turn(turn)
        if vaddr in self.resident or self.used + tokens > self.budget:
            return False
        self.policy.fault(vaddr, turn)
        self._admit(vaddr, tokens, turn, "prefetch")
        return True

    def drop(self, vaddr: int, turn: int, why: str) -> None:
        """Take a page out now (its note changed, or a plain-retrieval turn is cleared)."""
        if vaddr in self.resident and vaddr not in self.pinned:
            self._out(vaddr, turn, why)

    def _admit(self, vaddr: int, tokens: int, turn: int, why: str) -> None:
        self.resident[vaddr] = tokens
        self.source[vaddr] = why
        self.since[vaddr] = turn
        self.fresh.add(vaddr)
        self.stats.page_ins += 1
        self.stats.tokens_in += tokens
        self.policy.admitted(vaddr, turn, used=why == "fault")
        self.events.append({"turn": turn, "page": vaddr, "in": True, "why": why})

    def _evict(self, incoming: int, turn: int, candidates: list[int]) -> None:
        victim = self.policy.victim(candidates, incoming, turn)
        self.stats.evictions += 1
        self._out(victim, turn, f"room for p{incoming:06d}")

    def _out(self, vaddr: int, turn: int, why: str) -> None:
        del self.resident[vaddr]
        self.source.pop(vaddr, None)
        self.since.pop(vaddr, None)
        self.fresh.discard(vaddr)
        self.policy.evicted(vaddr, turn)
        self.events.append({"turn": turn, "page": vaddr, "in": False, "why": why})

    def take_events(self) -> list[dict[str, Any]]:
        out, self.events = self.events, []
        return out
