"""Tests for memory receipts: what a lookup records, every write logged, the chain."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from c5t.memory.store.config import MemoryConfig
from c5t.memory.store.context import build_context
from c5t.memory.store.lookup import lookup
from c5t.memory.store.receipts import GENESIS, ReceiptLog, verify
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import SMALL


@pytest.fixture
def logged(tmp_path, config: MemoryConfig):
    path = tmp_path / "r" / "receipts.jsonl"
    with MemoryStore(replace(config, receipts=path)) as store:
        store.add_many(SMALL)
        yield store, path


def lines(path) -> list[dict]:
    return [json.loads(raw) for raw in path.read_text("utf-8").splitlines()]


def test_lookup_receipt_says_layer_and_ids_not_text(logged) -> None:
    store, path = logged
    question = "Why is there no D term in the ratio controller?"
    lookup(store, question)
    lookup(store, "ADR-0101")
    lookup(store, "What tire pressure for the ratio race?")
    rows = [r for r in lines(path) if r["kind"] == "lookup"]
    assert [r["layer"] for r in rows] == ["L3", "L2", "none"]
    assert rows[0]["hits"][0]["id"] == "ADR-0101"
    assert rows[2]["hits"] == []
    raw = path.read_text("utf-8")
    assert question not in raw
    assert "derivative action" not in raw
    assert verify(path) == []


def test_every_write_kind_is_logged(logged) -> None:
    store, path = logged
    store.promote("q", "ADR-0101", "judge")
    store.mark_stale(["src/ratio.c"])
    build_context(store, "ratio_control")
    kinds = [r["kind"] for r in lines(path)]
    assert kinds == ["write", "promote", "stale", "context"]


def test_chain_catches_edits_and_removals(logged) -> None:
    store, path = logged
    for _ in range(3):
        lookup(store, "ADR-0101")
    original = path.read_text("utf-8").splitlines(keepends=True)
    path.write_text("".join(original[:1] + original[2:]), encoding="utf-8")
    assert any("prev_sha256" in p for p in verify(path))
    edited = original[1].replace('"L2"', '"L3"')
    path.write_text("".join([original[0], edited, *original[2:]]), encoding="utf-8")
    assert verify(path)
    path.write_text("not json\n", encoding="utf-8")
    assert verify(path) == ["line 1: not JSON"]


def test_log_reopens_at_the_last_hash(tmp_path) -> None:
    path = tmp_path / "r.jsonl"
    assert ReceiptLog(path)._last == GENESIS
    ReceiptLog(path).append({"kind": "write"})
    ReceiptLog(path).append({"kind": "write"})
    assert verify(path) == []
    with pytest.raises(ValueError):
        ReceiptLog(path).append({"kind": "other"})
