"""Meeting envelopes: PROPOSE, CHALLENGE, REBUTTAL, CONSENSUS_READY, DEADLOCK, NOTE.

The five first kinds are the plan's (F3 creates them, F4 reuses them). NOTE is the
read-only helper seat's message. Every envelope may carry ``idempotency_key`` (a resend with
the same key is a no-op) and ``ttl_seconds`` (an envelope that arrives after
``sent_at + ttl_seconds`` is refused), the fields of the plan's 3.5/011 block.

An envelope's ``id`` is the sha256 of its content, so the same envelope always has the
same id, on any machine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from c5t.core.hashing import sha256_json

from .errors import DecisionsError


class Kind(StrEnum):
    PROPOSE = "PROPOSE"
    CHALLENGE = "CHALLENGE"
    REBUTTAL = "REBUTTAL"
    CONSENSUS_READY = "CONSENSUS_READY"
    DEADLOCK = "DEADLOCK"
    NOTE = "NOTE"


REF_KINDS = ("source", "receipt")  # a source found by search (F2) or a judge receipt (F1)
NEEDS_BODY = (Kind.CHALLENGE, Kind.REBUTTAL, Kind.DEADLOCK, Kind.NOTE)


@dataclass(frozen=True)
class Ref:
    kind: str
    ref: str

    def __post_init__(self) -> None:
        if self.kind not in REF_KINDS:
            raise DecisionsError(f"citation kind must be one of {REF_KINDS}, got {self.kind!r}")
        if not self.ref.strip():
            raise DecisionsError("empty citation")

    def __str__(self) -> str:
        return f"{self.kind}:{self.ref}"

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "ref": self.ref}


def refs_from(rows: Any) -> tuple[Ref, ...]:
    return tuple(Ref(kind=str(r.get("kind", "")), ref=str(r.get("ref", ""))) for r in rows or ())


@dataclass(frozen=True)
class Option:
    """One answer on the table, explained before anyone chooses (plan step 8.4).

    ``why`` is the case for it, ``cost`` what it costs, ``number_origin`` where its number
    comes from, and ``evidence`` the sources or judge receipts it cites (at least one).
    """

    id: str
    title: str
    why: str
    cost: str
    number_origin: str
    evidence: tuple[Ref, ...]

    def __post_init__(self) -> None:
        if not self.id or any(c.isspace() for c in self.id) or self.id == "defer":
            raise DecisionsError(f"bad option id {self.id!r}")
        for name in ("title", "why", "cost", "number_origin"):
            if not getattr(self, name).strip():
                raise DecisionsError(f"option {self.id}: {name} is required before a choice")
        if not self.evidence:
            raise DecisionsError(f"option {self.id}: cite a source (F2) or a receipt (F1)")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "why": self.why,
            "cost": self.cost,
            "number_origin": self.number_origin,
            "evidence": [r.to_dict() for r in self.evidence],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Option:
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            why=str(data.get("why", "")),
            cost=str(data.get("cost", "")),
            number_origin=str(data.get("number_origin", "")),
            evidence=refs_from(data.get("evidence")),
        )


@dataclass(frozen=True)
class Envelope:
    """One message at the table. Which fields a kind needs is checked on creation."""

    kind: Kind
    seat: str
    round: int
    body: str = ""
    option: Option | None = None
    target: str = ""
    reply_to: str = ""
    withdraw: bool = False
    refs: tuple[Ref, ...] = ()
    idempotency_key: str = ""
    ttl_seconds: int | None = None
    sent_at: float | None = None
    id: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        _check_shape(self)
        object.__setattr__(self, "id", sha256_json(self._content())[:16])

    def _content(self) -> dict[str, Any]:
        data = self.to_dict()
        data.pop("id")
        return data

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "seat": self.seat,
            "round": self.round,
            "body": self.body,
            "option": self.option.to_dict() if self.option else None,
            "target": self.target,
            "reply_to": self.reply_to,
            "withdraw": self.withdraw,
            "refs": [r.to_dict() for r in self.refs],
            "idempotency_key": self.idempotency_key,
            "ttl_seconds": self.ttl_seconds,
            "sent_at": self.sent_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Envelope:
        try:
            kind = Kind(data.get("kind", ""))
        except ValueError as exc:
            raise DecisionsError(f"unknown envelope kind {data.get('kind')!r}") from exc
        option = data.get("option")
        envelope = cls(
            kind=kind,
            seat=str(data.get("seat", "")),
            round=int(data.get("round", 0)),
            body=str(data.get("body", "")),
            option=Option.from_dict(option) if option else None,
            target=str(data.get("target", "")),
            reply_to=str(data.get("reply_to", "")),
            withdraw=bool(data.get("withdraw", False)),
            refs=refs_from(data.get("refs")),
            idempotency_key=str(data.get("idempotency_key", "")),
            ttl_seconds=data.get("ttl_seconds"),
            sent_at=data.get("sent_at"),
        )
        if data.get("id") and data["id"] != envelope.id:
            raise DecisionsError(f"envelope id {data['id']} does not match its content")
        return envelope


def _check_shape(env: Envelope) -> None:
    if not env.seat:
        raise DecisionsError("envelope without a seat")
    if env.round < 1:
        raise DecisionsError("round starts at 1")
    if (env.kind is Kind.PROPOSE) != (env.option is not None):
        raise DecisionsError("PROPOSE carries exactly one option; other kinds carry none")
    if env.kind in NEEDS_BODY and not env.body.strip():
        raise DecisionsError(f"{env.kind.value} needs a body (the reason)")
    _check_links(env)
    if env.ttl_seconds is not None and (env.ttl_seconds <= 0 or env.sent_at is None):
        raise DecisionsError("ttl_seconds must be positive and needs sent_at")


def _check_links(env: Envelope) -> None:
    if env.kind is Kind.CHALLENGE and not env.target:
        raise DecisionsError("CHALLENGE needs the target option id")
    if env.kind is Kind.REBUTTAL and not env.reply_to:
        raise DecisionsError("REBUTTAL needs reply_to (the challenge envelope id)")
    if env.withdraw and env.kind is not Kind.REBUTTAL:
        raise DecisionsError("only a REBUTTAL can withdraw an option")
