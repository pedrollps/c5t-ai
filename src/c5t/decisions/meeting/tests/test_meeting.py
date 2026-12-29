"""Tests for a review meeting: consensus, reviewer is not author, no rubber stamp."""

from __future__ import annotations

import pytest

from c5t.decisions.meeting.envelopes import Envelope, Kind
from c5t.decisions.meeting.errors import RuleError
from c5t.decisions.meeting.meeting import Meeting, Phase

from .conftest import (
    SEATS,
    challenge,
    consensus_meeting,
    meeting,
    propose,
    ready,
    rebut,
    settled_meeting,
)


def test_meeting_needs_good_id_question_and_cap() -> None:
    with pytest.raises(RuleError, match="bad meeting id"):
        Meeting("M 1", "q", SEATS)
    with pytest.raises(RuleError, match="needs a question"):
        Meeting("M1", " ", SEATS)
    with pytest.raises(RuleError, match="3 rounds"):
        Meeting("M1", "q", SEATS, max_rounds=4)


def test_full_cycle_reaches_consensus() -> None:
    m = consensus_meeting()
    assert m.phase is Phase.CONSENSUS_READY
    status = m.status()
    assert status["waiting_for"] == [] and status["open_challenges"] == []
    assert status["options"][0]["challenges"] == 1


def test_reviewer_is_not_the_author() -> None:
    m = meeting()
    m.post(propose("qwen", "O1"))
    with pytest.raises(RuleError, match="reviewer must not be the author"):
        m.post(challenge("qwen", "O1"))


def test_only_author_rebuts_and_reply_must_be_a_challenge() -> None:
    m = meeting()
    m.post(propose("qwen", "O1"))
    c = m.post(challenge("luna", "O1"))
    with pytest.raises(RuleError, match="only the option's author"):
        m.post(rebut("luna", c.id))
    with pytest.raises(RuleError, match="not a challenge"):
        m.post(rebut("qwen", "nope"))


def test_no_rubber_stamp() -> None:
    m = meeting()
    with pytest.raises(RuleError, match="no live option"):
        m.post(ready("qwen"))
    m.post(propose("qwen", "O1"))
    with pytest.raises(RuleError, match="no rubber stamp"):
        m.post(ready("luna"))
    c = m.post(challenge("luna", "O1"))
    with pytest.raises(RuleError, match="open: O1"):
        m.post(ready("luna"))
    m.post(rebut("qwen", c.id))
    m.post(ready("luna"))
    assert m.status()["ready"] == ["luna"]


def test_new_challenge_clears_ready_marks() -> None:
    m = settled_meeting()
    m.post(ready("qwen"))
    m.post(challenge("owner", "O1", body="and the gain error?"))
    assert m.status()["ready"] == []
    with pytest.raises(RuleError, match="no rubber stamp"):
        m.post(ready("luna"))


def test_withdrawn_option_leaves_the_table() -> None:
    m = settled_meeting()
    m.post(propose("luna", "O2"))
    c = m.post(challenge("qwen", "O2"))
    m.post(rebut("luna", c.id, withdraw=True))
    assert [s.option.id for s in m.live_options()] == ["O1"]
    with pytest.raises(RuleError, match="no live option 'O2'"):
        m.post(challenge("qwen", "O2"))
    m.post(ready("qwen"))
    m.post(ready("luna"))
    assert m.phase is Phase.CONSENSUS_READY


def test_duplicate_option_refused() -> None:
    m = meeting()
    m.post(propose("qwen", "O1"))
    with pytest.raises(RuleError, match="already on the table"):
        m.post(propose("luna", "O1"))


@pytest.mark.parametrize(
    ("env", "match"),
    [
        (Envelope(Kind.PROPOSE, "Helper", 1, option=propose("x").option), "helper seat"),
        (Envelope(Kind.CONSENSUS_READY, "owner", 1), "chair seat"),
        (Envelope(Kind.DEADLOCK, "qwen", 1, body="stuck"), "model seat"),
        (Envelope(Kind.NOTE, "stranger", 1, body="hi"), "has no seat"),
        (Envelope(Kind.NOTE, "system", 1, body="hi"), "system seat"),
    ],
)
def test_who_may_post_what(env: Envelope, match: str) -> None:
    with pytest.raises(RuleError, match=match):
        meeting().post(env)


def test_helper_note_is_logged_but_changes_nothing() -> None:
    m = settled_meeting()
    m.post(Envelope(Kind.NOTE, "Helper", 1, body="looks fine"))
    assert m.label("Helper") == "Helper [cloud-helper]" and m.label("system") == "system"
    assert m.envelopes[-1].kind is Kind.NOTE
    assert m.status()["ready"] == []


def test_round_cap_and_deadlock() -> None:
    m = meeting()
    m.post(propose("qwen", "O1", rnd=1))
    with pytest.raises(RuleError, match="round must be 1 or 2"):
        m.post(challenge("luna", "O1", rnd=3))
    m.post(challenge("luna", "O1", rnd=2))
    with pytest.raises(RuleError, match="round must be 2 or 3"):
        m.post(Envelope(Kind.NOTE, "owner", 1, body="late"))
    m.post(Envelope(Kind.NOTE, "owner", 3, body="last round"))
    with pytest.raises(RuleError, match="round cap is 3"):
        m.post(Envelope(Kind.NOTE, "owner", 4, body="too far"))
    env = m.close()
    assert env.seat == "system" and "3 rounds" in env.body
    assert m.phase is Phase.DEADLOCK
    with pytest.raises(RuleError, match="nothing more can be posted"):
        m.post(Envelope(Kind.NOTE, "owner", 3, body="after"))
    with pytest.raises(RuleError, match="not OPEN"):
        m.close()


def test_new_round_clears_ready() -> None:
    m = settled_meeting()
    m.post(ready("qwen"))
    m.post(Envelope(Kind.NOTE, "owner", 2, body="next round"))
    assert m.status()["ready"] == [] and m.round == 2


def test_smaller_cap_and_chair_deadlock() -> None:
    m = meeting(max_rounds=1)
    with pytest.raises(RuleError, match="round cap is 1"):
        m.post(Envelope(Kind.NOTE, "owner", 2, body="x"))
    m.post(Envelope(Kind.DEADLOCK, "owner", 1, body="I stop here"))
    assert m.phase is Phase.DEADLOCK


def test_idempotency_key() -> None:
    m = settled_meeting()
    first = m.post(Envelope(Kind.CONSENSUS_READY, "qwen", 1, idempotency_key="k1"))
    again = m.post(Envelope(Kind.CONSENSUS_READY, "qwen", 1, idempotency_key="k1"))
    assert again is first and len(m.envelopes) == 4
    with pytest.raises(RuleError, match="already used"):
        m.post(Envelope(Kind.CONSENSUS_READY, "luna", 1, idempotency_key="k1"))


def test_ttl() -> None:
    m = meeting()
    env = Envelope(Kind.NOTE, "owner", 1, body="x", ttl_seconds=10, sent_at=100.0)
    with pytest.raises(RuleError, match="expired"):
        m.post(env, now=111.0)
    m.post(env, now=109.0)
    m.post(Envelope(Kind.NOTE, "owner", 1, body="y", ttl_seconds=1, sent_at=1.0))  # replay


def test_receipt_lookup() -> None:
    index = {"r-O1": "FAIL"}
    m = meeting(receipt_lookup=index.get)
    m.post(propose("qwen", "O1"))
    assert m.options["O1"].verdicts == {"r-O1": "FAIL"}
    with pytest.raises(RuleError, match="receipt r-O2 not found"):
        m.post(propose("luna", "O2"))


def test_replay_round_trip() -> None:
    m = consensus_meeting()
    again = Meeting.from_dict(m.to_dict())
    assert again.to_dict() == m.to_dict()
    assert again.phase is Phase.CONSENSUS_READY and again.status() == m.status()
