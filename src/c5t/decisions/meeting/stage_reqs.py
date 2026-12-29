"""Requirements inside a plan stage: drafted with their reasons, locked only by the stage owner.

Each requirement starts DRAFT. Anyone at the table may draft it or add a reason; every reason
says what kind it is, so nothing passes as more than it is:

- ``source``: a search answer kept as a stage turn, or a citation written out.
- ``check``: a verification check kept as a stage turn, with the verdict it printed.
- ``judgment``: the owner's own judgment, in their words (only the owner can give one).

Only the owner (the person who opened the stage) locks a requirement, and only once it has at
least one reason. A LOCKED requirement can't change; the owner unlocks it to change it, which
sends the stage back to requirements, and the old text stays in its history.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical

from .errors import DecisionsError
from .requirements import Requirement, content_sha256

DRAFT = "DRAFT"
LOCKED = "LOCKED"
KINDS = ("source", "check", "judgment")
TURN_MACHINE = {"source": "search", "check": "verification"}


class Requirements:
    """The stage's requirements.json: id -> criterion, status, reasons, history."""

    def __init__(self, path: Path, owner: str) -> None:
        self.path = path
        self.owner = owner

    def rows(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text("utf-8"))

    def locked(self) -> list[dict[str, Any]]:
        return [r for r in self.rows().values() if r["status"] == LOCKED]

    def draft(self, req_id: str, by: str, criterion: str, at: str) -> dict[str, Any]:
        """A new requirement, or new text for a DRAFT one (its reasons are kept)."""
        _who(by)
        Requirement(req_id, criterion)  # checks the id and the TOML
        rows = self.rows()
        old = rows.get(req_id)
        if old and old["status"] == LOCKED:
            raise DecisionsError(f"{req_id} is LOCKED; the owner unlocks it to change it")
        row = {
            "id": req_id,
            "criterion": criterion,
            "status": DRAFT,
            "revision": old["revision"] + 1 if old else 1,
            "drafted_by": by,
            "drafted_at": at,
            "reasons": old["reasons"] if old else [],
            "history": old["history"] if old else [],
        }
        return self._put(rows, row)

    def reason(
        self, req_id: str, by: str, kind: str, text: str, turn: dict[str, Any] | None, at: str
    ) -> dict[str, Any]:
        """Add one reason; a turn it points at must be the right machine's answer."""
        _who(by)
        rows = self.rows()
        row = self._get(rows, req_id)
        if kind not in KINDS:
            raise DecisionsError(f"a reason is one of {KINDS}, not {kind!r}")
        if kind == "judgment" and by != self.owner:
            raise DecisionsError(f"a judgment reason is the owner's ({self.owner}) own")
        reason = {"kind": kind, "by": by, "text": text.strip(), "at": at}
        if turn is not None:
            reason |= _from_turn(kind, turn)
        elif kind == "check" or not text.strip():
            raise DecisionsError(f"a {kind} reason needs the stage turn it comes from")
        row["reasons"].append(reason)
        return self._put(rows, row)

    def lock(self, req_id: str, by: str, at: str) -> dict[str, Any]:
        self._owner(by, "lock")
        rows = self.rows()
        row = self._get(rows, req_id)
        if not row["reasons"]:
            raise DecisionsError(f"{req_id} has no reason yet: add a source, a check or yours")
        row |= {"status": LOCKED, "locked_by": by, "locked_at": at}
        row["locked_sha256"] = content_sha256(row["criterion"])
        return self._put(rows, row)

    def unlock(self, req_id: str, by: str, why: str, at: str) -> dict[str, Any]:
        self._owner(by, "unlock")
        if not why.strip():
            raise DecisionsError("say why it is unlocked")
        rows = self.rows()
        row = self._get(rows, req_id)
        if row["status"] != LOCKED:
            raise DecisionsError(f"{req_id} is not LOCKED")
        row["history"].append({k: row.get(k) for k in ("revision", "criterion", "locked_sha256")})
        row |= {"status": DRAFT, "unlocked_by": by, "unlocked_at": at, "unlock_reason": why}
        return self._put(rows, row)

    def _owner(self, by: str, act: str) -> None:
        if by != self.owner:
            raise DecisionsError(f"only {self.owner}, who opened the stage, can {act} it")

    @staticmethod
    def _get(rows: dict[str, dict[str, Any]], req_id: str) -> dict[str, Any]:
        if req_id not in rows:
            raise DecisionsError(f"no requirement {req_id} in this stage")
        return rows[req_id]

    def _put(self, rows: dict[str, dict[str, Any]], row: dict[str, Any]) -> dict[str, Any]:
        rows[row["id"]] = row
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(canonical(rows) + b"\n")
        tmp.replace(self.path)
        return row


def _who(by: str) -> None:
    if not by.strip():
        raise DecisionsError("say who")


def _from_turn(kind: str, turn: dict[str, Any]) -> dict[str, Any]:
    want = TURN_MACHINE.get(kind)
    if want is None or turn.get("kind") != "ask" or turn.get("machine") != want:
        what = turn.get("kind", "?") + (f" to {turn['machine']}" if turn.get("machine") else "")
        raise DecisionsError(
            f"a {kind} reason needs an ask turn that {want or 'no machine'} answered; turn "
            f"{turn.get('n', '?')} is a {what} turn (stage status lists the turns)"
        )
    if kind == "check" and not turn.get("status"):
        raise DecisionsError("that check printed no verdict")
    return {"turn": turn["n"], "call": turn.get("call", ""), "status": turn.get("status", "")}
