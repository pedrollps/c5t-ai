"""Addresses are given once, never reused, and follow file and page order."""

import json

from c5t.memory.paging.addresses import AddressTable, label, parse
from c5t.memory.store.items import MemoryItem


def test_addresses_are_stable_and_in_file_order(store) -> None:
    table = AddressTable(store)
    assert table.sync() == {"new": 6, "changed": 0, "total": 6}
    before = {p.item_id: p.vaddr for p in table.pages()}
    assert [p.item_id for p in table.pages()][:3] == ["belt-0001", "belt-0002", "belt-0003"]
    store.add_many([MemoryItem("aaa-0001", "note", "a note added later sorts first by id")])
    assert table.sync()["new"] == 1
    after = {p.item_id: p.vaddr for p in table.pages()}
    assert all(after[i] == v for i, v in before.items())  # nobody renumbered
    assert after["aaa-0001"] == 7  # new notes get new numbers
    assert table.of("belt-0002").page == 2 and table.of("belt-0002").file == "belt.txt"
    assert table.next_page(before["belt-0001"]) == [before["belt-0002"]]
    assert table.next_page(before["belt-0003"]) == []


def test_an_edit_keeps_the_address_and_marks_the_page_changed(store) -> None:
    table = AddressTable(store)
    table.sync()
    old = table.of("pack-0001")
    version = table.version()
    data = store.get("pack-0001").to_dict() | {"text": "battery pack voltage, measured again"}
    store.db.execute("UPDATE items SET data = ? WHERE id = 'pack-0001'", (json.dumps(data),))
    assert table.version() > version
    assert table.sync()["changed"] == 1
    new = table.of("pack-0001")
    assert new.vaddr == old.vaddr and new.sha != old.sha and new.changed


def test_a_stale_note_counts_as_changed(store) -> None:
    table = AddressTable(store)
    table.sync()
    store.mark_items_stale(["belt-0003"])
    table.sync()
    page = table.of("belt-0003")
    assert page.changed and not page.live


def test_labels_round_trip() -> None:
    assert label(42) == "p000042" and parse("p000042") == 42 and parse("x42") is None
