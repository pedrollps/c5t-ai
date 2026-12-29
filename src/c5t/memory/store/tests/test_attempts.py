"""Tests for tries: the dead-end block, the brake at 3, who may lift it, the history."""

from __future__ import annotations

import pytest

from c5t.memory.store.attempts import Attempts
from c5t.memory.store.items import ItemStatus
from c5t.memory.store.store import MemoryStore
from c5t.memory.store.tests.conftest import item

D1, D2, D3, D4 = ("1" * 64, "2" * 64, "3" * 64, "4" * 64)


@pytest.fixture
def attempts() -> Attempts:
    return Attempts(MemoryStore())


def test_same_failed_diff_is_blocked_and_cited(attempts: Attempts) -> None:
    assert attempts.check("I-1", D1).allowed
    seq = attempts.record("I-1", D1, "fail", "aaaa1111")
    verdict = attempts.check("I-1", D1)
    assert not verdict.allowed and verdict.cites == (f"attempt:{seq}",)
    assert attempts.check("I-1", D2).allowed
    assert attempts.check("I-2", D1).allowed  # another intent may try it


def test_three_failures_trip_the_brake(attempts: Attempts) -> None:
    for diff in (D1, D2, D3):
        attempts.record("I-1", diff, "fail", "aaaa1111", agent="pi")
    assert attempts.brake_on("I-1")
    verdict = attempts.check("I-1", D4)
    assert not verdict.allowed and verdict.reason.startswith("BREAKER")
    assert [h["agent"] for h in attempts.history("I-1")] == ["pi", "pi", "pi"]


def test_passes_dont_count_and_only_owner_resets(attempts: Attempts) -> None:
    attempts.record("I-1", D1, "pass")
    for diff in (D2, D3, D4):
        attempts.record("I-1", diff, "fail", "aaaa1111")
    for who in ("rule", "model", "system"):
        with pytest.raises(ValueError, match="only"):
            attempts.reset("I-1", who, "because")
    with pytest.raises(ValueError, match="why"):
        attempts.reset("I-1", "owner", " ")
    attempts.reset("I-1", "owner", "new approach agreed")
    assert not attempts.brake_on("I-1") and attempts.failures_since_reset("I-1") == 0
    assert attempts.check("I-1", "5" * 64).allowed
    assert not attempts.check("I-1", D2).allowed  # the old dead ends still block


def test_verified_dead_end_blocks_unverified_only_warns() -> None:
    store = MemoryStore()
    store.add(
        item(
            "DEAD-1",
            "Kp 3 oscillates",
            kind="dead_end",
            source="judge",
            error_fp="aaaa1111",
            diff=D1,
        )
    )
    store.add(
        item(
            "IMP-1",
            "old try",
            kind="dead_end",
            status=ItemStatus.UNVERIFIED,
            source="import",
            error_fp="bbbb2222",
            diff=D2,
        )
    )
    attempts = Attempts(store)
    blocked = attempts.check("I-9", D1)
    assert not blocked.allowed and blocked.cites == ("DEAD-1",)
    warned = attempts.check("I-9", D2)
    assert warned.allowed and "IMP-1" in warned.warnings[0]


def test_record_rules(attempts: Attempts) -> None:
    with pytest.raises(ValueError, match="outcome"):
        attempts.record("I-1", D1, "maybe")
    with pytest.raises(ValueError, match="error_fp"):
        attempts.record("I-1", D1, "fail")
