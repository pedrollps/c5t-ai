"""Shared test helpers. Every test runs offline: sockets are blocked."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest

from c5t.decisions.meeting.envelopes import Envelope, Kind, Option, Ref
from c5t.decisions.meeting.meeting import Meeting
from c5t.decisions.meeting.seats import Role, Seat

ROOT = Path(__file__).resolve().parent.parent
ZETA = ROOT / "fixtures" / "zeta_meeting"

SEATS = (
    Seat("owner", Role.CHAIR),
    Seat("qwen", Role.MODEL, "qwen3-local"),
    Seat("luna", Role.MODEL, "luna-local"),
    Seat("Helper", Role.HELPER, "cloud-helper"),
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def option(option_id: str = "O1", **kw: Any) -> Option:
    kw.setdefault("title", f"option {option_id}")
    kw.setdefault("why", "because")
    kw.setdefault("cost", "some cost")
    kw.setdefault("number_origin", "judge receipt")
    kw.setdefault("evidence", (Ref("receipt", f"r-{option_id}"),))
    return Option(id=option_id, **kw)


def propose(seat: str, option_id: str = "O1", rnd: int = 1, **kw: Any) -> Envelope:
    return Envelope(Kind.PROPOSE, seat, rnd, option=option(option_id), **kw)


def challenge(seat: str, target: str, rnd: int = 1, body: str = "why?") -> Envelope:
    return Envelope(Kind.CHALLENGE, seat, rnd, target=target, body=body)


def rebut(seat: str, reply_to: str, rnd: int = 1, withdraw: bool = False) -> Envelope:
    return Envelope(Kind.REBUTTAL, seat, rnd, reply_to=reply_to, body="answer", withdraw=withdraw)


def ready(seat: str, rnd: int = 1) -> Envelope:
    return Envelope(Kind.CONSENSUS_READY, seat, rnd)


def meeting(**kw: Any) -> Meeting:
    kw.setdefault("requirements", ("R-OS",))
    return Meeting("M1", "What zeta keeps overshoot at or under 5 %?", SEATS, **kw)


def settled_meeting(**kw: Any) -> Meeting:
    """One option by qwen, challenged by luna and answered: ready can be marked."""
    m = meeting(**kw)
    m.post(propose("qwen", "O1"))
    c = m.post(challenge("luna", "O1"))
    m.post(rebut("qwen", c.id))
    return m


def consensus_meeting(**kw: Any) -> Meeting:
    m = settled_meeting(**kw)
    m.post(ready("qwen"))
    m.post(ready("luna"))
    return m


def load(name: str) -> Any:
    return json.loads((ZETA / name).read_text("utf-8"))
