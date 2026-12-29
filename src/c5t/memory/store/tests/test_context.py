"""Tests for building context: scope order, verified items only, the token budget."""

from __future__ import annotations

from c5t.memory.store.context import build_context
from c5t.memory.store.items import ItemStatus
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import item


def test_scope_priority_and_fixed_order(store: MemoryStore) -> None:
    block = build_context(store, "ratio_control")
    assert block.ids == ["DEAD-00", "ADR-0101", "ADR-0102", "EQ-01"]
    assert block.text.splitlines()[0].startswith("[DEAD-00] (dead_end, judge)")
    assert build_context(store, "ratio_control") == block


def test_only_verified_and_live(store: MemoryStore) -> None:
    store.add(item("N-1", "a note", status=ItemStatus.UNVERIFIED, source="note"))
    store.mark_stale(["src/ratio.c"])
    assert build_context(store, "ratio_control").ids == ["ADR-0101", "ADR-0102", "EQ-01"]
    assert build_context(store, "thermal").ids == []


def test_budget_cuts_the_tail(store: MemoryStore) -> None:
    full = build_context(store, "ratio_control")
    small = build_context(store, "ratio_control", budget=full.tokens - 1)
    assert small.ids == full.ids[:-1]
    assert small.tokens <= small.budget
    assert build_context(store, "ratio_control", budget=0).ids == []
