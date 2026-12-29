"""Tests for memory items: what makes one verified, ids, text, round trips."""

from __future__ import annotations

import pytest

from c5t.memory.store.items import ItemError, ItemStatus, MemoryItem


def test_verified_needs_judge_or_decision() -> None:
    with pytest.raises(ItemError):
        MemoryItem("A-1", "decision", "text", status=ItemStatus.VERIFIED, source="note")
    MemoryItem("A-1", "decision", "text", status=ItemStatus.VERIFIED, source="judge")


def test_error_fp_and_diff_go_together() -> None:
    with pytest.raises(ItemError):
        MemoryItem("D-1", "dead_end", "text", error_fp="abcd1234")


@pytest.mark.parametrize("bad_id", ["", "  ", "has space"])
def test_bad_ids(bad_id: str) -> None:
    with pytest.raises(ItemError):
        MemoryItem(bad_id, "note", "text")


def test_empty_text() -> None:
    with pytest.raises(ItemError):
        MemoryItem("N-1", "note", "  ")


def test_round_trip_keeps_unknown_fields_in_extra() -> None:
    item = MemoryItem.from_dict(
        {"id": "P-1", "kind": "param", "text": "Kp is 1.6", "files": ["a.c"], "sub": "x"}
    )
    assert item.extra == {"sub": "x"}
    assert item.status is ItemStatus.UNVERIFIED
    again = MemoryItem.from_dict(item.to_dict())
    assert again == item


def test_unknown_status() -> None:
    with pytest.raises(ItemError):
        MemoryItem.from_dict({"id": "P-1", "kind": "param", "text": "x", "status": "maybe"})
