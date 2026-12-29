"""Tests for the memory store: nothing overwritten, supersede, resolve, promote."""

from __future__ import annotations

import sqlite3

import pytest

from c5t.memory.store.config import MemoryConfig
from c5t.memory.store.glossary import Glossary
from c5t.memory.store.items import ItemError, ItemStatus
from c5t.memory.store.lookup import lookup
from c5t.memory.store.store import MemoryStore, StoreError
from c5t.memory.store.tests.conftest import GROUPS, SMALL, item


def test_nothing_is_overwritten(store: MemoryStore) -> None:
    with pytest.raises(ItemError):
        store.add(item("ADR-0101", "another text"))


def test_supersede_keeps_the_old_item_readable(store: MemoryStore) -> None:
    store.supersede("ADR-0102", item("ADR-0199", "Maximum percent overshoot is 5 percent."))
    old = store.get("ADR-0102")
    assert old is not None
    assert old.status is ItemStatus.SUPERSEDED
    assert old.superseded_by == "ADR-0199"
    assert store.body("ADR-0102") == ""
    assert [h.id for h in lookup(store, "What overshoot is allowed?").hits] == ["ADR-0199"]


def test_supersede_needs_a_live_item(store: MemoryStore) -> None:
    with pytest.raises(ItemError):
        store.supersede("NOPE", item("X-1", "text"))
    store.supersede("ADR-0102", item("ADR-0199", "new"))
    with pytest.raises(ItemError):
        store.supersede("ADR-0102", item("ADR-0200", "newer"))


def test_resolve_follows_the_chain(store: MemoryStore) -> None:
    store.supersede("ADR-0102", item("ADR-0199", "five percent"))
    store.supersede("ADR-0199", item("ADR-0299", "four percent"))
    live, via = store.resolve("ADR-0102")
    assert live is not None
    assert live.id == "ADR-0299"
    assert via == ["ADR-0102", "ADR-0199"]


def test_stale_items_leave_search_and_keys(store: MemoryStore) -> None:
    assert store.mark_stale([".\\SRC\\ratio.c"]) == ["DEAD-00"]
    assert store.get("DEAD-00").status is ItemStatus.STALE
    assert store.key("dead", "aaaa1111|bbbb2222cccc") is None
    assert lookup(store, "Has diff bbbb2222cccc failed for error aaaa1111?").reason == (
        "dead_end_never_tried"
    )
    assert store.mark_stale(["other.c"]) == []


def test_promote_rules(store: MemoryStore) -> None:
    with pytest.raises(ItemError):
        store.promote("q", "ADR-0101", "worker")
    with pytest.raises(ItemError):
        store.promote("q", "NOPE", "judge")
    assert store.promote("Which loop type?", "ADR-0101", "judge") is True


def test_promote_off(config: MemoryConfig) -> None:
    from dataclasses import replace

    with MemoryStore(replace(config, promote=False)) as store:
        store.add_many(SMALL)
        assert store.promote("Which loop type?", "ADR-0101", "decision") is False
        assert lookup(store, "Which loop type?").layer != "L2"


def test_store_persists_and_reindexes_on_glossary_change(tmp_path) -> None:
    db = tmp_path / "m" / "memory.db"
    with MemoryStore(MemoryConfig(db=db)) as store:
        store.add_many(SMALL)
        store.promote("Which loop type?", "ADR-0101", "judge")
        assert not lookup(store, "Why no d term?").found
    with MemoryStore(MemoryConfig(db=db, glossary=Glossary(GROUPS))) as store:
        assert len(store.items()) == len(SMALL)
        assert lookup(store, "Which loop type?").reason == "question_key"
        assert lookup(store, "Why no d term?").ids[0] == "ADR-0101"


def test_wrong_schema_version(tmp_path) -> None:
    db = tmp_path / "memory.db"
    MemoryStore(MemoryConfig(db=db)).close()
    con = sqlite3.connect(db)
    con.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    with pytest.raises(StoreError):
        MemoryStore(MemoryConfig(db=db))


def test_superseded_item_added_directly_stays_out_of_search() -> None:
    with MemoryStore() as store:
        store.add(item("P-1-v2", "Kp of the ratio loop is 1.6."))
        store.add(
            item(
                "P-1-v1",
                "Kp of the ratio loop is 2.5.",
                status=ItemStatus.SUPERSEDED,
                source="decision",
                superseded_by="P-1-v2",
            )
        )
        assert lookup(store, "Kp ratio loop").ids == ["P-1-v2"]
        assert lookup(store, "Show P-1-v1").ids == ["P-1-v2"]


def test_add_many_is_all_or_nothing(tmp_path) -> None:
    db = tmp_path / "memory.db"
    with MemoryStore(MemoryConfig(db=db)) as store:
        with pytest.raises(ItemError):
            store.add_many([*SMALL, SMALL[0]])  # the repeat fails the whole batch
        assert store.items() == []
        assert store.add_many(SMALL) == len(SMALL)
    with MemoryStore(MemoryConfig(db=db)) as store:
        assert len(store.items()) == len(SMALL)


def test_old_store_rows_are_tied_to_items_on_open(tmp_path) -> None:
    db = tmp_path / "memory.db"
    with MemoryStore(MemoryConfig(db=db)) as store:
        store.add_many(SMALL)
        want = {it.id: store.body(it.id) for it in SMALL}
    con = sqlite3.connect(db)  # make it look like a store from before rowids were tied
    con.execute("DELETE FROM fts")
    con.executemany(
        "INSERT INTO fts (rowid, id, body) VALUES (?, ?, ?)",
        [(1000 + n, k, v) for n, (k, v) in enumerate(want.items())],
    )
    con.execute("DELETE FROM meta WHERE key = 'fts_rowid'")
    con.commit()
    con.close()
    with MemoryStore(MemoryConfig(db=db)) as store:
        assert {it.id: store.body(it.id) for it in SMALL} == want
        store.supersede("ADR-0102", item("ADR-0199", "Maximum percent overshoot is 5 percent."))
        assert store.body("ADR-0102") == ""
