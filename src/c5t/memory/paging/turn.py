"""One turn of paging: route, page in what the turn needs, serve the main model, log why.

Order in a turn: (1) drop cached pages whose note changed; (2) route (rules, else one tev1
call); (3) page in the explicit addresses and the top search results for each query, cut by
Adaptive-k or a fixed k; (4) prefetch co-used pages into free room; (5) the main model asks for
pages by address (hits and faults are counted); (6) end the turn: learn co-use, decay the
heat weights, write one log line with every page let in or out and why.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from c5t.memory.store.lookup import lookup
from c5t.memory.store.store import MemoryStore

from .adaptive_k import cut
from .addresses import AddressTable, label
from .cache import L1Cache
from .policies import Heat
from .prefetch import CoAccess
from .router import Model, StandIn, route


@dataclass
class Pager:
    store: MemoryStore
    cache: L1Cache
    model: Model = field(default_factory=StandIn)
    adaptive: bool = True  # Adaptive-k cut; False keeps a fixed k
    k: int = 5
    prefetch: bool = False  # measured: no gain on either session, more tokens (see README)
    coaccess: CoAccess = field(default_factory=CoAccess)
    turn: int = 0
    _used: list[int] = field(default_factory=list)
    _ranked: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.table = AddressTable(self.store)
        self._stamp: int | None = None

    def _sync(self) -> None:
        """New or edited notes get their address before the turn (only when notes changed)."""
        stamp = self.table.version()
        if stamp != self._stamp:
            self.table.sync()
            self._stamp = stamp

    def start(self, text: str, search: bool = True) -> dict[str, Any]:
        """Steps 1-4 for a new turn (search=False: demand paging only); what was routed."""
        self.turn += 1
        self._used, self._ranked = [], []
        self._sync()
        self._drop_changed()
        if not search:
            return {"route": "none", "page_in_queries": [], "addresses": [], "by": "off"}
        chosen = route(text, self.model)
        for vaddr in chosen.addresses:
            self._page_in(vaddr, "pager")
        for query in chosen.page_in_queries:
            for vaddr in self._search(query):
                self._page_in(vaddr, "pager")
        if self.prefetch:
            self._prefetch()
        return chosen.to_dict()

    def _prefetch(self) -> None:
        for vaddr in list(self._ranked):
            for partner in [*self.coaccess.partners(vaddr), *self.table.next_page(vaddr)]:
                page = self.table.get(partner)
                if page and page.live:
                    self.cache.prefetch(partner, page.tokens, self.turn)

    def need(self, vaddr: int) -> bool:
        """Step 5: the main model asks for a page. True on a hit."""
        page = self.table.get(vaddr)
        if page is None or not page.live:
            return False
        self._used.append(vaddr)
        return self.cache.access(vaddr, page.tokens, self.turn)

    def end(self, question: str = "") -> dict[str, Any]:
        """Step 6: learn, decay, and the turn's log line (addresses and reasons, no note text)."""
        self.coaccess.record(self._used)
        policy = self.cache.policy
        changes: list[dict[str, Any]] = []
        if isinstance(policy, Heat):
            changes = [c for c in policy.tuner.log if c["turn"] == self.turn]
            policy.tuner.tick()
        return {
            "turn": self.turn,
            "question": question,
            "paged": [dict(e, page=label(e["page"])) for e in self.cache.take_events()],
            "used": [label(v) for v in self._used],
            "weight_changes": changes,
            "l1_tokens": self.cache.used,
        }

    def render(self, layout: str = "best-first") -> str:
        """The L1 block, in one of two orders.

        best-first: pinned pages, then this turn's best match first, then the rest by address.
        Lost in the Middle (arXiv 2307.03172) found the start of the context is used best.
        stable: pinned pages, then pages kept from earlier turns by address, then this turn's
        new pages. The start stays the same from turn to turn, so llama-server's prompt cache
        reuses it (measured in c5t-llama-2026-12-26).
        """
        order = self._stable() if layout == "stable" else self._best_first()
        return "\n\n".join(f"[{label(v)}]\n{self.table.text(v)}" for v in order)

    def _stable(self) -> list[int]:
        pinned = sorted(self.cache.pinned)
        new = [v for v in self._ranked if self.cache.since.get(v) == self.turn]
        kept = sorted(v for v in self.cache.resident if v not in pinned and v not in new)
        return pinned + kept + new

    def _best_first(self) -> list[int]:
        order = sorted(self.cache.pinned)
        order += [v for v in self._ranked if v in self.cache.resident and v not in order]
        return order + sorted(v for v in self.cache.resident if v not in order)

    def _search(self, query: str) -> list[int]:
        hits = lookup(self.store, query, 10).hits
        strength = [-h.score if h.score is not None else 1e9 for h in hits]
        keep = cut(strength) if self.adaptive else self.k
        out = []
        for hit in hits[:keep]:
            page = self.table.of(hit.id)
            if page:
                out.append(page.vaddr)
        return out

    def _page_in(self, vaddr: int, why: str) -> None:
        page = self.table.get(vaddr)
        placed = page and page.live and self.cache.page_in(vaddr, page.tokens, self.turn, why)
        if placed and vaddr not in self._ranked:
            self._ranked.append(vaddr)

    def _drop_changed(self) -> None:
        rows = self.store.db.execute("SELECT vaddr FROM page_table WHERE changed = 1").fetchall()
        for (vaddr,) in rows:
            self.cache.drop(vaddr, self.turn, "note changed")
        self.store.db.execute("UPDATE page_table SET changed = 0 WHERE changed = 1")
