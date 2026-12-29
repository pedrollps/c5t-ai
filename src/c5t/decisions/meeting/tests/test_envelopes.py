"""Tests for meeting envelopes: content-hash ids, round trips, shape and citations."""

from __future__ import annotations

import pytest

from c5t.decisions.meeting.envelopes import Envelope, Kind, Option, Ref
from c5t.decisions.meeting.errors import DecisionsError
from c5t.decisions.meeting.seats import Role, Seat, check_table

from .conftest import SEATS, option, propose


def test_id_is_content_hash_and_stable() -> None:
    a = propose("qwen", "O1")
    b = propose("qwen", "O1")
    assert a.id == b.id and len(a.id) == 16
    assert propose("luna", "O1").id != a.id


def test_round_trip_keeps_id() -> None:
    env = Envelope(
        Kind.REBUTTAL,
        "qwen",
        2,
        reply_to="abc",
        body="x",
        withdraw=True,
        refs=(Ref("source", "s1"),),
        idempotency_key="k",
        ttl_seconds=5,
        sent_at=10.0,
    )
    again = Envelope.from_dict(env.to_dict())
    assert again == env and again.id == env.id


def test_from_dict_refuses_wrong_id_and_unknown_kind() -> None:
    data = propose("qwen").to_dict()
    data["id"] = "0" * 16
    with pytest.raises(DecisionsError, match="does not match"):
        Envelope.from_dict(data)
    with pytest.raises(DecisionsError, match="unknown envelope kind"):
        Envelope.from_dict({"kind": "VOTE"})


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"kind": Kind.NOTE, "seat": "", "round": 1, "body": "x"}, "without a seat"),
        ({"kind": Kind.NOTE, "seat": "a", "round": 0, "body": "x"}, "round starts"),
        ({"kind": Kind.PROPOSE, "seat": "a", "round": 1}, "exactly one option"),
        ({"kind": Kind.NOTE, "seat": "a", "round": 1, "option": option()}, "exactly one"),
        ({"kind": Kind.CHALLENGE, "seat": "a", "round": 1, "target": "O1"}, "needs a body"),
        ({"kind": Kind.CHALLENGE, "seat": "a", "round": 1, "body": "x"}, "target option"),
        ({"kind": Kind.REBUTTAL, "seat": "a", "round": 1, "body": "x"}, "reply_to"),
        ({"kind": Kind.NOTE, "seat": "a", "round": 1, "body": "x", "withdraw": True}, "withdraw"),
        ({"kind": Kind.NOTE, "seat": "a", "round": 1, "body": "x", "ttl_seconds": 5}, "sent_at"),
        (
            {
                "kind": Kind.NOTE,
                "seat": "a",
                "round": 1,
                "body": "x",
                "ttl_seconds": 0,
                "sent_at": 1.0,
            },
            "positive",
        ),
    ],
)
def test_shape_rules(kwargs: dict, match: str) -> None:
    with pytest.raises(DecisionsError, match=match):
        Envelope(**kwargs)


@pytest.mark.parametrize("field", ["title", "why", "cost", "number_origin"])
def test_option_needs_explanation(field: str) -> None:
    with pytest.raises(DecisionsError, match=field):
        option(**{field: " "})


def test_option_needs_citation_and_good_id() -> None:
    with pytest.raises(DecisionsError, match="cite a source"):
        option(evidence=())
    for bad in ("", "has space", "defer"):
        with pytest.raises(DecisionsError, match="bad option id"):
            option(bad)
    assert Option.from_dict(option().to_dict()) == option()


def test_ref_rules() -> None:
    with pytest.raises(DecisionsError, match="citation kind"):
        Ref("hunch", "x")
    with pytest.raises(DecisionsError, match="empty citation"):
        Ref("source", " ")
    assert str(Ref("receipt", "r1")) == "receipt:r1"


def test_seats_and_table() -> None:
    assert SEATS[3].label == "Helper [cloud-helper]"
    assert SEATS[0].label == "owner"
    assert Seat.from_dict(SEATS[1].to_dict()) == SEATS[1]
    with pytest.raises(DecisionsError, match="unknown role"):
        Seat.from_dict({"name": "x", "role": "boss"})
    with pytest.raises(DecisionsError, match="bad seat name"):
        Seat("a b", Role.CHAIR)
    with pytest.raises(DecisionsError, match="needs its model"):
        Seat("q", Role.MODEL)


@pytest.mark.parametrize(
    ("seats", "match"),
    [
        ((*SEATS, Seat("qwen", Role.MODEL, "m")), "unique"),
        ((*SEATS, Seat("system", Role.MODEL, "m")), "reserved"),
        (SEATS[1:], "exactly one chair"),
        (SEATS[:2], "two or more model"),
        ((*SEATS, Seat("sys", Role.SYSTEM)), "added by the meeting"),
    ],
)
def test_table_rules(seats: tuple, match: str) -> None:
    with pytest.raises(DecisionsError, match=match):
        check_table(seats)
