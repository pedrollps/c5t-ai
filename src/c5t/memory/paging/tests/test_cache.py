"""The L1 cache: hits and faults, pinned pages, this turn's pages kept, prefetch never evicts."""

import pytest

from c5t.memory.paging.cache import L1Cache, PinError
from c5t.memory.paging.policies import LRU


def test_hits_faults_and_eviction() -> None:
    cache = L1Cache(100, LRU())
    assert cache.access(1, 60, 1) is False  # a fault copies the page in
    assert cache.access(1, 60, 2) is True
    assert cache.access(2, 60, 3) is False  # evicts page 1
    assert set(cache.resident) == {2}
    assert cache.stats.to_dict()["hit_rate"] == round(1 / 3, 4)


def test_pins_are_never_evicted_and_have_a_cap() -> None:
    cache = L1Cache(100, LRU(), pin_share=0.3)
    cache.pin(9, 25, 0)
    with pytest.raises(PinError):
        cache.pin(8, 10, 0)  # 35 > 30
    cache.access(1, 70, 1)
    cache.access(2, 70, 2)
    assert 9 in cache.resident and 2 in cache.resident and 1 not in cache.resident


def test_the_pager_does_not_push_out_its_own_pages_from_this_turn() -> None:
    cache = L1Cache(100, LRU())
    assert cache.page_in(1, 60, 1, "pager")
    assert cache.page_in(2, 60, 1, "pager") is False  # skipped, page 1 stays
    assert cache.access(3, 60, 1) is False  # the model's own fault may push page 1 out
    assert set(cache.resident) == {3}


def test_prefetch_only_uses_free_room() -> None:
    cache = L1Cache(100, LRU())
    cache.access(1, 60, 1)
    assert cache.prefetch(2, 60, 1) is False
    assert cache.prefetch(3, 30, 1) is True
    assert cache.access(3, 30, 2) is True
    assert cache.stats.hits_by_source["prefetch"] == 1
