"""L1: the fixed context put at the top of the prompt before the first turn.

Built without an LLM from the task's scope (prefetch by locality, as in a CPU cache):
verified, live items of that scope, dead ends first, then decisions, parameters and
equations, each group in id order, until the token budget is spent. The order is fixed so
llama.cpp and cloud prompt caching can reuse the same prefix turn after turn.
"""

from __future__ import annotations

from dataclasses import dataclass

from .items import L1_PRIORITY, ItemStatus
from .store import MemoryStore
from .text import estimate_tokens


@dataclass(frozen=True)
class ContextBlock:
    scope: str
    ids: list[str]
    tokens: int
    budget: int
    text: str


def build_context(store: MemoryStore, scope: str, budget: int | None = None) -> ContextBlock:
    budget = store.config.l1_budget_tokens if budget is None else budget
    chosen = [
        it
        for it in store.items()
        if it.scope == scope and it.status is ItemStatus.VERIFIED and it.kind in L1_PRIORITY
    ]
    chosen.sort(key=lambda it: (L1_PRIORITY[it.kind], it.id))
    lines: list[str] = []
    ids: list[str] = []
    used = 0
    for item in chosen:
        line = f"[{item.id}] ({item.kind}, {item.source}) {item.text}"
        cost = estimate_tokens(line)
        if used + cost > budget:
            break
        lines.append(line)
        ids.append(item.id)
        used += cost
    store.record({"kind": "context", "scope": scope, "item_ids": ids, "tokens": used})
    return ContextBlock(scope=scope, ids=ids, tokens=used, budget=budget, text="\n".join(lines))
