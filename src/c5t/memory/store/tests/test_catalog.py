"""The library map is the same on every rebuild, and names shelves by their own words."""

from c5t.memory.store.catalog import catalog, to_markdown
from c5t.memory.store.config import MemoryConfig
from c5t.memory.store.embedders import HashEmbedder
from c5t.memory.store.galaxy import Galaxy
from c5t.memory.store.items import MemoryItem
from c5t.memory.store.store import MemoryStore

NOTES = [
    MemoryItem("B1", "note", "battery pack voltage sag under load at low charge"),
    MemoryItem("B2", "note", "battery cell balancing keeps the pack voltage even"),
    MemoryItem("B3", "note", "battery charge limit set by cell temperature"),
    MemoryItem("G1", "note", "gearbox ratio sweep for the eCVT pulley clamp force"),
    MemoryItem("G2", "note", "pulley clamp force slips the belt at high ratio"),
    MemoryItem("G3", "note", "belt slip on the eCVT pulley when clamp force drops"),
]


def _map(notes: list[MemoryItem]) -> dict:
    with MemoryStore(MemoryConfig()) as store:
        store.add_many(notes)
        Galaxy(store, HashEmbedder(), shelves=2).build()
        return catalog(store)


def test_rebuild_gives_the_same_map_whatever_the_order_notes_came_in() -> None:
    first = _map(NOTES)
    assert first == _map(list(reversed(NOTES)))
    assert first["notes"] == 6
    assert [s["shelf"] for s in first["shelves"]] == list(range(1, len(first["shelves"]) + 1))


def test_shelves_are_named_by_words_their_notes_use() -> None:
    cat = _map(NOTES)
    for shelf in cat["shelves"]:
        texts = " ".join(n.text for n in NOTES if n.id in shelf["ids"])
        assert all(word in texts for word in shelf["name"])
    assert "Shelf 1" in to_markdown(cat)


def test_no_shelves_yet_says_what_to_run() -> None:
    with MemoryStore(MemoryConfig()) as store:
        assert "galaxy" in catalog(store)["next"]
