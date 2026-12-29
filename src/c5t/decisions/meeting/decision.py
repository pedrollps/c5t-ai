"""The owner's choice at the end of a meeting, and who approved it.

Every decision records who approved it: the owner, a rule, a model or the system (plan F4:
"toda aprovação registra quem aprovou"). Only the owner's decision is ``accepted`` and only
the owner's decision can lock requirements; any other approver leaves a ``proposed`` record.

The choice must be an option that is still on the table, or ``defer``. Choosing an option
whose cited receipt says FAIL needs ``accept_fail`` and a reason, and the ADR shows it.

D3 (the barrier against forged approvals) is still open in the plan. ``sign`` and
``verify_signature`` add an HMAC-SHA256 over the decision with a key the caller passes in
(for example one derived from a password typed at merge time); the key is never stored.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from c5t.core.hashing import canonical

from .errors import RuleError
from .meeting import Meeting, Phase

DEFER = "defer"


class Approver(StrEnum):
    OWNER = "owner"
    RULE = "rule"
    MODEL = "model"
    SYSTEM = "system"


@dataclass(frozen=True)
class Decision:
    meeting_id: str
    choice: str
    approver: Approver
    approver_name: str
    reason: str
    decided_at: float
    locks: tuple[str, ...] = ()
    accept_fail: bool = False
    signature: str = ""

    @property
    def accepted(self) -> bool:
        return self.approver is Approver.OWNER and self.choice != DEFER

    def payload(self) -> bytes:
        data = self.to_dict()
        data.pop("signature")
        return canonical(data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "meeting_id": self.meeting_id,
            "choice": self.choice,
            "approver": self.approver.value,
            "approver_name": self.approver_name,
            "reason": self.reason,
            "decided_at": self.decided_at,
            "locks": list(self.locks),
            "accept_fail": self.accept_fail,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Decision:
        try:
            approver = Approver(data.get("approver", ""))
        except ValueError as exc:
            raise RuleError(f"unknown approver {data.get('approver')!r}") from exc
        return cls(
            meeting_id=str(data.get("meeting_id", "")),
            choice=str(data.get("choice", "")),
            approver=approver,
            approver_name=str(data.get("approver_name", "")),
            reason=str(data.get("reason", "")),
            decided_at=float(data.get("decided_at", 0.0)),
            locks=tuple(data.get("locks", ())),
            accept_fail=bool(data.get("accept_fail", False)),
            signature=str(data.get("signature", "")),
        )


def decide(meeting: Meeting, decision: Decision) -> Decision:
    """Check a decision against the meeting and mark the meeting DECIDED."""
    if meeting.phase not in (Phase.CONSENSUS_READY, Phase.DEADLOCK):
        raise RuleError(f"meeting is {meeting.phase.value}: decide after consensus or deadlock")
    if decision.meeting_id != meeting.id:
        raise RuleError("decision is for another meeting")
    if not decision.reason.strip() or not decision.approver_name.strip():
        raise RuleError("a decision needs the approver's name and a reason")
    _check_choice(meeting, decision)
    _check_locks(meeting, decision)
    meeting.phase = Phase.DECIDED
    return decision


def _check_choice(meeting: Meeting, decision: Decision) -> None:
    if decision.choice == DEFER:
        return
    live = {s.option.id: s for s in meeting.live_options()}
    if decision.choice not in live:
        raise RuleError(f"choice must be a live option or {DEFER!r}, got {decision.choice!r}")
    failed = [r for r, v in live[decision.choice].verdicts.items() if v == "FAIL"]
    if failed and not decision.accept_fail:
        raise RuleError(f"option {decision.choice} cites FAIL receipts {failed}: accept_fail")


def _check_locks(meeting: Meeting, decision: Decision) -> None:
    if not decision.locks:
        return
    if not decision.accepted:
        raise RuleError("only the owner's decision on an option can lock requirements")
    outside = sorted(set(decision.locks) - set(meeting.requirements))
    if outside:
        raise RuleError(f"requirements {outside} were not on this meeting's agenda")


def sign(decision: Decision, key: bytes) -> Decision:
    if not key:
        raise RuleError("empty signing key")
    digest = hmac.new(key, decision.payload(), "sha256").hexdigest()
    return replace(decision, signature=digest)


def verify_signature(decision: Decision, key: bytes) -> bool:
    if not decision.signature or not key:
        return False
    expected = hmac.new(key, decision.payload(), "sha256").hexdigest()
    return hmac.compare_digest(expected, decision.signature)
