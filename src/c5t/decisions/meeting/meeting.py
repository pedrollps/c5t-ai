"""The F3 meeting: propose, challenge, rebut, mark ready, or deadlock, inside a round cap.

Rules (plan step 8.2 and the 3.5 block's tests):

- Two or more model seats and the owner at the table; a helper seat only posts notes.
- Every option cites a source or a judge receipt and says why, what it costs and where its
  number comes from (checked by ``Option``). When a ``receipt_lookup`` is given, every cited
  receipt must exist and its verdict is kept next to the option.
- Reviewer is not the author: a seat never challenges its own option.
- Only the option's author answers a challenge (REBUTTAL), and may withdraw the option.
- No rubber stamp: a seat may mark the table ready only when every live option was
  challenged by someone other than its author and every challenge on it was answered. Any
  new proposal, challenge or rebuttal clears the ready marks.
- When every model seat marked ready, the meeting is CONSENSUS_READY and goes to the owner.
- Round cap (3 by default): an envelope for round 4 is refused; ``close`` ends the meeting
  with a DEADLOCK from the system seat. The owner can still decide after a deadlock.
- Resending an envelope with the same ``idempotency_key`` returns the first one; a
  different envelope under a used key is refused. An expired envelope (``ttl_seconds``)
  is refused.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, cast

from .envelopes import Envelope, Kind, Option
from .errors import RuleError
from .seats import SYSTEM_SEAT, Role, Seat, check_table

VERDICTS = ("PASS", "FAIL", "INDETERMINATE", "SKIPPED")
ReceiptLookup = Callable[[str], str | None]


class Phase(StrEnum):
    OPEN = "OPEN"
    CONSENSUS_READY = "CONSENSUS_READY"
    DEADLOCK = "DEADLOCK"
    DECIDED = "DECIDED"


@dataclass
class OptionState:
    option: Option
    author: str
    challenges: list[str] = field(default_factory=list)
    answered: set[str] = field(default_factory=set)
    withdrawn: bool = False
    verdicts: dict[str, str] = field(default_factory=dict)

    @property
    def settled(self) -> bool:
        """Challenged at least once and every challenge answered."""
        return bool(self.challenges) and set(self.challenges) <= self.answered

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.option.id,
            "title": self.option.title,
            "author": self.author,
            "challenges": len(self.challenges),
            "answered": len(self.answered),
            "withdrawn": self.withdrawn,
            "verdicts": dict(sorted(self.verdicts.items())),
        }


class Meeting:
    def __init__(
        self,
        meeting_id: str,
        question: str,
        seats: tuple[Seat, ...],
        *,
        requirements: tuple[str, ...] = (),
        max_rounds: int = 3,
        external_ref: str = "",
        receipt_lookup: ReceiptLookup | None = None,
        notes: tuple[dict[str, str], ...] = (),
    ) -> None:
        if not meeting_id or any(c.isspace() for c in meeting_id):
            raise RuleError(f"bad meeting id {meeting_id!r}")
        if not question.strip():
            raise RuleError("a meeting needs a question")
        if not 1 <= max_rounds <= 3:
            raise RuleError("the plan caps a meeting at 3 rounds")
        check_table(seats)
        self.id = meeting_id
        self.question = question
        self.seats = {s.name: s for s in seats}
        self.requirements = requirements
        self.notes = notes  # unconfirmed plan-stage notes: shown, never a source
        self.max_rounds = max_rounds
        self.external_ref = external_ref
        self.receipt_lookup = receipt_lookup
        self.envelopes: list[Envelope] = []
        self.options: dict[str, OptionState] = {}
        self.phase = Phase.OPEN
        self.round = 1
        self._ready: set[str] = set()
        self._keys: dict[str, Envelope] = {}
        self._challenges: dict[str, str] = {}  # challenge envelope id -> option id

    # -- reading --------------------------------------------------------------------------

    def live_options(self) -> list[OptionState]:
        return [s for s in self.options.values() if not s.withdrawn]

    def model_seats(self) -> list[str]:
        return [s.name for s in self.seats.values() if s.role is Role.MODEL]

    def label(self, seat: str) -> str:
        return self.seats[seat].label if seat in self.seats else seat

    def status(self) -> dict[str, Any]:
        return {
            "meeting": self.id,
            "question": self.question,
            "phase": self.phase.value,
            "round": self.round,
            "max_rounds": self.max_rounds,
            "options": [s.summary() for s in self.options.values()],
            "ready": sorted(self._ready),
            "waiting_for": sorted(set(self.model_seats()) - self._ready),
            "open_challenges": self.open_challenges(),
            **({"plan_stage_notes": [dict(n) for n in self.notes]} if self.notes else {}),
        }

    def open_challenges(self) -> list[str]:
        return [
            env_id
            for env_id, option_id in self._challenges.items()
            if not self.options[option_id].withdrawn
            and env_id not in self.options[option_id].answered
        ]

    # -- writing --------------------------------------------------------------------------

    def post(self, env: Envelope, now: float | None = None) -> Envelope:
        """Apply one envelope. ``now`` (epoch seconds) is used for ``ttl_seconds``."""
        if env.idempotency_key and env.idempotency_key in self._keys:
            first = self._keys[env.idempotency_key]
            if first != env:
                raise RuleError(f"idempotency_key {env.idempotency_key!r} already used")
            return first
        self._check_can_post(env, now)
        HANDLERS[env.kind](self, env)
        self.envelopes.append(env)
        if env.idempotency_key:
            self._keys[env.idempotency_key] = env
        return env

    def close(self, reason: str = "", now: float | None = None) -> Envelope:
        """End an open meeting with a DEADLOCK from the system seat (round cap reached)."""
        if self.phase is not Phase.OPEN:
            raise RuleError(f"meeting is {self.phase.value}, not OPEN")
        body = reason or f"no consensus within {self.max_rounds} rounds"
        return self.post(
            Envelope(Kind.DEADLOCK, SYSTEM_SEAT, self.round, body=body, sent_at=now), now
        )

    def _check_can_post(self, env: Envelope, now: float | None) -> None:
        if self.phase is not Phase.OPEN:
            raise RuleError(f"meeting is {self.phase.value}; nothing more can be posted")
        if env.seat != SYSTEM_SEAT and env.seat not in self.seats:
            raise RuleError(f"{env.seat!r} has no seat at this table")
        if _expired(env, now):
            raise RuleError(f"envelope expired (ttl_seconds {env.ttl_seconds})")
        role = Role.SYSTEM if env.seat == SYSTEM_SEAT else self.seats[env.seat].role
        if env.kind not in ALLOWED[role]:
            raise RuleError(f"a {role.value} seat cannot post {env.kind.value}")
        self._check_round(env)

    def _check_round(self, env: Envelope) -> None:
        if env.round < self.round or env.round > self.round + 1:
            raise RuleError(f"round must be {self.round} or {self.round + 1}, got {env.round}")
        if env.round > self.max_rounds:
            raise RuleError(f"round cap is {self.max_rounds}: close the meeting with DEADLOCK")
        if env.round > self.round:
            self.round = env.round
            self._ready.clear()

    def _propose(self, env: Envelope) -> None:
        option = cast(Option, env.option)  # Envelope checks that PROPOSE has one
        if option.id in self.options:
            raise RuleError(f"option {option.id} is already on the table")
        verdicts = self._verdicts(option)
        self.options[option.id] = OptionState(option, env.seat, verdicts=verdicts)
        self._ready.clear()

    def _verdicts(self, option: Option) -> dict[str, str]:
        if self.receipt_lookup is None:
            return {}
        verdicts = {}
        for ref in option.evidence:
            if ref.kind == "receipt":
                verdict = self.receipt_lookup(ref.ref)
                if verdict not in VERDICTS:
                    raise RuleError(f"option {option.id}: receipt {ref.ref} not found")
                verdicts[ref.ref] = str(verdict)
        return verdicts

    def _challenge(self, env: Envelope) -> None:
        state = self.options.get(env.target)
        if state is None or state.withdrawn:
            raise RuleError(f"no live option {env.target!r} to challenge")
        if state.author == env.seat:
            raise RuleError("reviewer must not be the author: a seat cannot challenge itself")
        state.challenges.append(env.id)
        self._challenges[env.id] = state.option.id
        self._ready.clear()

    def _rebut(self, env: Envelope) -> None:
        option_id = self._challenges.get(env.reply_to)
        if option_id is None:
            raise RuleError(f"reply_to {env.reply_to!r} is not a challenge in this meeting")
        state = self.options[option_id]
        if state.author != env.seat:
            raise RuleError("only the option's author answers its challenges")
        state.answered.add(env.reply_to)
        state.withdrawn = state.withdrawn or env.withdraw
        self._ready.clear()

    def _consensus(self, env: Envelope) -> None:
        live = self.live_options()
        if not live:
            raise RuleError("no live option on the table")
        unsettled = [s.option.id for s in live if not s.settled]
        if unsettled:
            raise RuleError(
                "no rubber stamp: every option needs a challenge from another seat and an "
                f"answer to each challenge first (open: {', '.join(unsettled)})"
            )
        self._ready.add(env.seat)
        if self._ready >= set(self.model_seats()):
            self.phase = Phase.CONSENSUS_READY

    def _deadlock(self, _env: Envelope) -> None:
        self.phase = Phase.DEADLOCK

    def _note(self, _env: Envelope) -> None:
        """Notes change nothing; they stay in the log."""

    # -- saving ---------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "seats": [s.to_dict() for s in self.seats.values()],
            "requirements": list(self.requirements),
            "max_rounds": self.max_rounds,
            "external_ref": self.external_ref,
            "envelopes": [e.to_dict() for e in self.envelopes],
            "verdicts": {o: dict(sorted(s.verdicts.items())) for o, s in self.options.items()},
            **({"plan_stage_notes": [dict(n) for n in self.notes]} if self.notes else {}),
        }

    @classmethod
    def from_dict(
        cls, data: dict[str, Any], receipt_lookup: ReceiptLookup | None = None
    ) -> Meeting:
        """Rebuild a meeting by replaying its envelopes (ttl is not checked on replay).

        Without a ``receipt_lookup`` the verdicts saved with the meeting are used, so a
        reloaded meeting keeps the judge's verdicts it had when each option was proposed.
        """
        saved = {r: v for row in data.get("verdicts", {}).values() for r, v in row.items()}
        meeting = cls(
            str(data.get("id", "")),
            str(data.get("question", "")),
            tuple(Seat.from_dict(s) for s in data.get("seats", ())),
            requirements=tuple(data.get("requirements", ())),
            max_rounds=int(data.get("max_rounds", 3)),
            external_ref=str(data.get("external_ref", "")),
            receipt_lookup=receipt_lookup or (saved.get if saved else None),
            notes=tuple(data.get("plan_stage_notes", ())),
        )
        for row in data.get("envelopes", ()):
            meeting.post(Envelope.from_dict(row))
        return meeting


def _expired(env: Envelope, now: float | None) -> bool:
    if env.ttl_seconds is None or env.sent_at is None or now is None:
        return False
    return now > env.sent_at + env.ttl_seconds


HANDLERS: dict[Kind, Callable[[Meeting, Envelope], None]] = {
    Kind.PROPOSE: Meeting._propose,
    Kind.CHALLENGE: Meeting._challenge,
    Kind.REBUTTAL: Meeting._rebut,
    Kind.CONSENSUS_READY: Meeting._consensus,
    Kind.DEADLOCK: Meeting._deadlock,
    Kind.NOTE: Meeting._note,
}

ALLOWED: dict[Role, tuple[Kind, ...]] = {
    Role.CHAIR: (Kind.PROPOSE, Kind.CHALLENGE, Kind.REBUTTAL, Kind.DEADLOCK, Kind.NOTE),
    Role.MODEL: (Kind.PROPOSE, Kind.CHALLENGE, Kind.REBUTTAL, Kind.CONSENSUS_READY, Kind.NOTE),
    Role.HELPER: (Kind.NOTE,),
    Role.SYSTEM: (Kind.DEADLOCK,),
}
