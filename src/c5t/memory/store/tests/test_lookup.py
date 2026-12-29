"""Tests for memory lookup: by id, superseded items, dead ends, search candidates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest

from c5t.memory.store.config import ConfigError, MemoryConfig
from c5t.memory.store.lookup import NOT_FOUND_NEXT, coverage, lookup
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import SMALL, item
from c5t.memory.store.vector import OffVectorLayer, rrf


def test_id_in_question_is_l2(store: MemoryStore) -> None:
    result = lookup(store, "What did ADR-0101 and EQ-01 decide?")
    assert (result.layer, result.reason, result.ids) == ("L2", "id", ["ADR-0101", "EQ-01"])
    assert result.hits[0].candidate is False


def test_superseded_id_goes_to_the_new_item(store: MemoryStore) -> None:
    store.supersede("ADR-0102", item("ADR-0199", "Overshoot limit is 5 percent."))
    result = lookup(store, "What did ADR-0102 decide?")
    assert result.ids == ["ADR-0199"]
    assert result.hits[0].via == ["ADR-0102"]


def test_dead_end_pair(store: MemoryStore) -> None:
    hit = lookup(store, "Has diff bbbb2222cccc already failed for error aaaa1111?")
    assert (hit.layer, hit.reason, hit.ids) == ("L2", "dead_end", ["DEAD-00"])
    never = lookup(store, "Has diff 1234abcd5678 failed for error aaaa1111?")
    assert (never.layer, never.reason, never.found) == ("L2", "dead_end_never_tried", False)


def test_question_key_after_promotion(store: MemoryStore) -> None:
    question = "Which controller type did we pick?"
    store.promote(question, "ADR-0101", "judge")
    result = lookup(store, "which CONTROLLER type did we pick")
    assert (result.layer, result.reason, result.ids) == ("L2", "question_key", ["ADR-0101"])


def test_search_hit_is_a_candidate(store: MemoryStore) -> None:
    result = lookup(store, "Why is there no D term in the ratio controller?")
    assert result.layer == "L3"
    assert result.ids[0] == "ADR-0101"
    assert result.hits[0].candidate is True
    assert result.hits[0].score is not None
    assert result.coverage is not None
    assert result.coverage >= result.cutoff


def test_unverified_hit_keeps_its_seal(store: MemoryStore) -> None:
    hit = lookup(store, "RUN-1").hits[0]
    assert hit.status == "unverified"
    assert hit.candidate is True


def test_below_cutoff_is_not_found(store: MemoryStore) -> None:
    result = lookup(store, "What tire pressure did we choose for the ratio race?")
    assert (result.layer, result.reason, result.found) == ("none", "below_cutoff", False)
    assert result.to_dict()["next"] == NOT_FOUND_NEXT


def test_cutoff_zero_returns_the_closest(config: MemoryConfig) -> None:
    with MemoryStore(replace(config, not_found_cutoff=0.0)) as store:
        store.add_many(SMALL)
        assert lookup(store, "What tire pressure did we choose for the ratio race?").found


def test_no_match_at_all(store: MemoryStore) -> None:
    result = lookup(store, "zebra quartz")
    assert (result.layer, result.reason, result.coverage) == ("none", "no_match", 0.0)
    assert lookup(store, "the of a").reason == "no_match"


def test_k_limits_hits(store: MemoryStore) -> None:
    assert len(lookup(store, "ratio", k=1).hits) <= 1


def test_to_dict_without_text(store: MemoryStore) -> None:
    data = lookup(store, "ADR-0101").to_dict(with_text=False)
    assert "text" not in data["hits"][0]
    assert data["found"] is True
    assert "next" not in data


def test_coverage() -> None:
    assert coverage("ratio gain", "the ratio loop gain") == 1.0
    assert coverage("ratio gains", "ratio gain") == 0.5
    assert coverage("ratio gains", "ratio gain", stem=True) == 1.0
    assert coverage("", "anything") == 0.0


class FakeVector:
    name = "fake"

    def __init__(self, ranked: Sequence[str]) -> None:
        self.ranked = list(ranked)
        self.indexed: list[str] = []

    def index(self, docs: Sequence[tuple[str, str]]) -> None:
        self.indexed = [doc_id for doc_id, _ in docs]

    def search(self, text: str, k: int) -> list[tuple[str, float]]:
        del text
        return [(doc_id, 1.0) for doc_id in self.ranked[:k]]


def test_vector_layer_is_merged_with_rrf(config: MemoryConfig) -> None:
    fake = FakeVector(["ADR-0102", "ADR-0101"])
    with MemoryStore(replace(config, not_found_cutoff=0.0), vector=fake) as store:
        store.add_many(SMALL)
        assert "RUN-1" in fake.indexed
        result = lookup(store, "derivative ratio loop")
        assert set(result.ids[:2]) == {"ADR-0101", "ADR-0102"}


def test_vector_layer_is_off_by_default(store: MemoryStore) -> None:
    assert isinstance(store.vector, OffVectorLayer)
    assert store.vector.search("anything", 5) == []


def test_config_refuses_vector_on() -> None:
    with pytest.raises(ConfigError):
        MemoryConfig(vector_enabled=True)


def test_rrf_order_and_ties() -> None:
    assert rrf([["a", "b"], ["b", "c"]]) == ["b", "a", "c"]
    assert rrf([["x"], ["y"]]) == ["x", "y"]
    assert rrf([["a", "b", "c"]], limit=2) == ["a", "b"]


def test_a_mistyped_word_is_fixed_to_the_notes_word() -> None:
    from c5t.memory.store.config import MemoryConfig
    from c5t.memory.store.items import MemoryItem
    from c5t.memory.store.lookup import lookup
    from c5t.memory.store.store import MemoryStore

    notes = [
        MemoryItem("N1", "note", "O sobrepico do traço com zeta 0,3 passa de 37 por cento."),
        MemoryItem("N2", "note", "A tensão do barramento fica em 48 volts no carro."),
    ]
    for spelling, expect in ((True, ["N1"]), (False, [])):
        with MemoryStore(MemoryConfig(spelling=spelling)) as store:
            store.add_many(notes)
            got = lookup(store, "qual o sobrpeico?")
            assert got.ids[:1] == expect
            assert got.spelled == ({"sobrpeico": "sobrepico"} if spelling else {})
    with MemoryStore(MemoryConfig()) as store:  # a word the notes use is never changed
        store.add_many(notes)
        assert lookup(store, "tensão do barramento").spelled == {}
