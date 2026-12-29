"""Shared notes for the paging tests: two small files of numbered pages."""

import pytest

from c5t.memory.store.config import MemoryConfig
from c5t.memory.store.items import MemoryItem
from c5t.memory.store.store import MemoryStore

TEXTS = {
    "belt-0001": "belt slip on the eCVT pulley when the clamp force drops at high ratio",
    "belt-0002": "clamp force map for the pulley set by the ratio controller",
    "belt-0003": "belt temperature limit of 90 degrees from the supplier sheet",
    "pack-0001": "battery pack voltage sag under load at low state of charge",
    "pack-0002": "cell balancing keeps the battery pack voltage even across cells",
    "pack-0003": "battery charge current limit set by cell temperature",
}


def notes() -> list[MemoryItem]:
    return [
        MemoryItem(i, "note", t, extra={"file": i.split("-")[0] + ".txt"}) for i, t in TEXTS.items()
    ]


@pytest.fixture
def store():
    with MemoryStore(MemoryConfig(promote=False)) as s:
        s.add_many(notes())
        yield s
