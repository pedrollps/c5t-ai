"""Tests for the planner: it wakes only on change, finds the gaps, orders steps by their needs."""

from __future__ import annotations

from pathlib import Path

from c5t.memory.store.items import ItemStatus
from c5t.memory.store.planner import fingerprint, plan, wake
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import item

U = ItemStatus.UNVERIFIED


def _store(tau_status: ItemStatus = U) -> MemoryStore:
    store = MemoryStore()
    store.add(item("EQ-tau", "tau = R C", kind="equation", status=tau_status))
    store.add(item("SRC-book", "Textbook, eq. 10.8", kind="source", status=U))
    store.add(item("CLAIM-1", "The RC time constant is 1 s, from EQ-tau.", kind="note", status=U))
    store.add(item("OLD-1", "Belt ratio measured", kind="note", status=ItemStatus.STALE))
    return store


def test_plan_lists_checks_rechecks_and_claims_with_needs() -> None:
    p = plan(_store())
    actions = {(s.action, s.target) for s in p.steps}
    assert ("check", "EQ-tau") in actions and ("check", "SRC-book") in actions
    assert ("recheck", "OLD-1") in actions
    verify = next(s for s in p.steps if s.action == "verify")
    assert verify.target == "CLAIM-1" and verify.needs == ("EQ-tau",)
    assert "CLAIM-1" not in p.ready and "EQ-tau" in p.ready
    assert not p.done


def test_verified_object_closes_its_gap_and_frees_the_claim() -> None:
    p = plan(_store(ItemStatus.VERIFIED))
    assert ("check", "EQ-tau") not in {(s.action, s.target) for s in p.steps}
    assert "CLAIM-1" in p.ready


def test_done_when_nothing_is_missing() -> None:
    store = MemoryStore()
    store.add(item("EQ-x", "x = 1", kind="equation"))
    assert plan(store).done


def test_wake_only_on_change(tmp_path: Path) -> None:
    store, state = _store(), tmp_path / "planner.json"
    first = wake(store, state)
    assert first is not None and state.is_file()
    assert wake(store, state) is None  # nothing changed: the planner sleeps
    before = fingerprint(store)
    store.add(item("EQ-new", "v = L di/dt", kind="equation", status=U))
    assert fingerprint(store) != before
    again = wake(store, state)
    assert again is not None and ("check", "EQ-new") in {(s.action, s.target) for s in again.steps}
