"""Tests for deciding: consensus or deadlock, only the owner locks, defer, accept-fail."""

from __future__ import annotations

from dataclasses import replace

import pytest

from c5t.decisions.meeting.decision import (
    Approver,
    Decision,
    decide,
    sign,
    verify_signature,
)
from c5t.decisions.meeting.envelopes import Envelope, Kind
from c5t.decisions.meeting.errors import RuleError
from c5t.decisions.meeting.meeting import Phase

from .conftest import consensus_meeting, meeting, propose


def make(choice: str = "O1", **kw) -> Decision:
    kw.setdefault("approver", Approver.OWNER)
    kw.setdefault("approver_name", "Owner")
    kw.setdefault("reason", "best margin")
    kw.setdefault("decided_at", 1_766_448_000.0)
    return Decision("M1", choice, **kw)


def test_decide_after_consensus() -> None:
    m = consensus_meeting()
    d = decide(m, make(locks=("R-OS",)))
    assert d.accepted and m.phase is Phase.DECIDED
    with pytest.raises(RuleError, match="DECIDED"):
        decide(m, make())


def test_decide_needs_consensus_or_deadlock() -> None:
    m = meeting()
    m.post(propose("qwen", "O1"))
    with pytest.raises(RuleError, match="OPEN"):
        decide(m, make())
    m.close()
    assert decide(m, make()).choice == "O1"


def test_decision_checks() -> None:
    m = consensus_meeting()
    with pytest.raises(RuleError, match="another meeting"):
        decide(m, replace(make(), meeting_id="M2"))
    with pytest.raises(RuleError, match="name and a reason"):
        decide(m, make(reason=" "))
    with pytest.raises(RuleError, match="live option"):
        decide(m, make("O9"))
    with pytest.raises(RuleError, match="agenda"):
        decide(m, make(locks=("R-OTHER",)))


def test_only_owner_locks_and_defer_locks_nothing() -> None:
    m = consensus_meeting()
    with pytest.raises(RuleError, match="only the owner"):
        decide(m, make(approver=Approver.MODEL, approver_name="qwen", locks=("R-OS",)))
    with pytest.raises(RuleError, match="only the owner"):
        decide(m, make("defer", locks=("R-OS",)))
    d = decide(m, make(approver=Approver.RULE, approver_name="rule-7"))
    assert not d.accepted


def test_defer_is_allowed() -> None:
    m = consensus_meeting()
    assert not decide(m, make("defer")).accepted


def test_fail_receipt_needs_accept_fail() -> None:
    m = meeting(receipt_lookup={"r-O1": "FAIL"}.get)
    m.post(propose("qwen", "O1"))
    m.post(Envelope(Kind.DEADLOCK, "owner", 1, body="enough"))
    with pytest.raises(RuleError, match="FAIL receipts"):
        decide(m, make())
    assert decide(m, make(accept_fail=True)).accept_fail


def test_signature() -> None:
    d = sign(make(), b"typed-at-merge")
    assert len(d.signature) == 64
    assert verify_signature(d, b"typed-at-merge")
    assert not verify_signature(d, b"wrong")
    assert not verify_signature(replace(d, choice="O2"), b"typed-at-merge")
    assert not verify_signature(make(), b"typed-at-merge")
    assert not verify_signature(d, b"")
    with pytest.raises(RuleError, match="empty signing key"):
        sign(make(), b"")


def test_round_trip() -> None:
    d = sign(make(locks=("R-OS",)), b"k")
    assert Decision.from_dict(d.to_dict()) == d
    with pytest.raises(RuleError, match="unknown approver"):
        Decision.from_dict({"approver": "boss"})
