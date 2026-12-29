"""LRU, ARC and heat pick victims as their papers say; self-tuning is bounded and logged."""

from c5t.memory.paging.policies import ARC, LRU, Heat, make
from c5t.memory.paging.tuning import Tuner


def test_lru_evicts_the_page_used_longest_ago() -> None:
    lru = LRU()
    for v, t in ((1, 1), (2, 2), (3, 3)):
        lru.admitted(v, t, used=True)
    lru.hit(1, 4)
    assert lru.victim([1, 2, 3], 9, 5) == 2


def test_arc_ghost_hit_in_b1_grows_the_recency_target() -> None:
    arc = ARC()
    for v in (1, 2):
        arc.admitted(v, 1, used=True)
    arc.hit(2, 2)  # 2 moves to T2 (seen twice)
    assert list(arc.t1) == [1] and list(arc.t2) == [2]
    assert arc.victim([1, 2], 3, 3) == 1  # T1 over its target p=0
    arc.evicted(1, 3)
    assert list(arc.b1) == [1]
    arc.fault(1, 4)  # asked again: recency was undervalued
    assert arc.p >= 1
    arc.admitted(1, 4, used=True)
    assert 1 in arc.t2 and 1 not in arc.b1


def test_heat_keeps_the_page_used_more_and_tuning_follows_refaults() -> None:
    heat = Heat(mu=10)
    heat.admitted(1, 1, used=True)
    heat.admitted(2, 1, used=True)
    heat.hit(1, 2)
    assert heat.victim([1, 2], 9, 3) == 2
    heat.evicted(2, 3)
    heat.fault(2, 4)  # refault of a page seen once: recency weight goes up
    assert heat.tuner.weights.recency == 1.25
    assert heat.tuner.log == [
        {"turn": 4, "fault": 2, "visits_then": 1, "weight": "recency", "old": 1.0, "new": 1.25}
    ]


def test_tuning_is_clamped_and_decays_back() -> None:
    tuner = Tuner(step=1.0, high=2.0, decay=0.5)
    for turn in range(5):
        tuner.refault(7, 3, turn)
    assert tuner.weights.visits == 2.0 and len(tuner.log) == 1  # clamped, one logged change
    tuner.tick()
    assert tuner.weights.visits == 1.5


def test_same_events_same_weights() -> None:
    def replay() -> list:
        heat = make("heat")
        for t in range(1, 30):
            heat.admitted(t % 7, t, used=True)
            heat.evicted((t + 3) % 7, t)
            heat.fault((t + 3) % 7, t + 1)
            heat.tuner.tick()
        return heat.tuner.log

    assert replay() == replay()
