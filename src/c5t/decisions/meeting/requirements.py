"""Requirements: born DRAFT (measured, never blocks), LOCKED only by the owner's decision.

A requirement is a ``criteria.toml`` block plus an optional STL formula (rtamt syntax; the
core does not parse STL, the control pack does). The book that holds them lives outside the
worktree, so changing a copy inside the worktree never changes what the judge uses
(``effective``), and ``check`` compares a copy with the book:

- DRAFT: changes freely, no decision needed; a differing copy is reported, never blocking.
- LOCKED: the book refuses changes; a differing copy is FAIL and blocks. Changing a locked
  requirement takes a new decision by the owner (``relock``), and the old text stays in
  ``history`` (nothing is deleted or overwritten).
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_json
from c5t.core.replace import replace as replace_file

from .decision import Decision
from .errors import RequirementError


class ReqStatus(StrEnum):
    DRAFT = "DRAFT"
    LOCKED = "LOCKED"


@dataclass(frozen=True)
class Requirement:
    id: str
    criterion: str
    stl: str = ""
    status: ReqStatus = ReqStatus.DRAFT
    revision: int = 1
    locked_sha256: str = ""
    locked_by: str = ""
    history: tuple[dict[str, Any], ...] = field(default=())

    def __post_init__(self) -> None:
        if not self.id or any(c.isspace() for c in self.id):
            raise RequirementError(f"bad requirement id {self.id!r}")
        try:
            parsed = tomllib.loads(self.criterion)
        except tomllib.TOMLDecodeError as exc:
            raise RequirementError(f"{self.id}: criterion is not valid TOML: {exc}") from exc
        if not parsed:
            raise RequirementError(f"{self.id}: empty criterion")

    @property
    def sha256(self) -> str:
        return content_sha256(self.criterion, self.stl)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "criterion": self.criterion,
            "stl": self.stl,
            "status": self.status.value,
            "revision": self.revision,
            "locked_sha256": self.locked_sha256,
            "locked_by": self.locked_by,
            "history": list(self.history),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Requirement:
        try:
            status = ReqStatus(data.get("status", "DRAFT"))
        except ValueError as exc:
            raise RequirementError(f"{data.get('id')!r}: unknown status") from exc
        return cls(
            id=str(data.get("id", "")),
            criterion=str(data.get("criterion", "")),
            stl=str(data.get("stl", "")),
            status=status,
            revision=int(data.get("revision", 1)),
            locked_sha256=str(data.get("locked_sha256", "")),
            locked_by=str(data.get("locked_by", "")),
            history=tuple(data.get("history", ())),
        )


def content_sha256(criterion: str, stl: str = "") -> str:
    """Hash of what a requirement says; line ends are normalized so Windows copies match."""
    return sha256_json({"criterion": _norm(criterion), "stl": _norm(stl)})


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


@dataclass(frozen=True)
class CheckOutcome:
    requirement: str
    status: str
    blocking: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirement": self.requirement,
            "status": self.status,
            "blocking": self.blocking,
            "reason": self.reason,
        }


class RequirementBook:
    """All requirements of a project, kept in one JSON file outside the worktree."""

    def __init__(self, requirements: dict[str, Requirement] | None = None) -> None:
        self.items: dict[str, Requirement] = dict(requirements or {})

    def get(self, req_id: str) -> Requirement:
        if req_id not in self.items:
            raise RequirementError(f"no requirement {req_id!r}")
        return self.items[req_id]

    def draft(self, req_id: str, criterion: str, stl: str = "") -> Requirement:
        """Add a DRAFT, or change one (revision + 1). A LOCKED one is refused."""
        old = self.items.get(req_id)
        if old is None:
            new = Requirement(req_id, criterion, stl)
        elif old.status is ReqStatus.LOCKED:
            raise RequirementError(f"{req_id} is LOCKED: changing it takes a decision by the owner")
        elif old.sha256 == content_sha256(criterion, stl):
            return old
        else:
            new = replace(
                old,
                criterion=criterion,
                stl=stl,
                revision=old.revision + 1,
                history=(*old.history, _entry(old)),
            )
        self.items[req_id] = new
        return new

    def lock(self, req_id: str, decision: Decision, adr_id: str) -> Requirement:
        old = self.get(req_id)
        _check_lock(req_id, decision)
        if old.status is ReqStatus.LOCKED:
            raise RequirementError(f"{req_id} is already LOCKED (use relock with new text)")
        new = replace(old, status=ReqStatus.LOCKED, locked_sha256=old.sha256, locked_by=adr_id)
        self.items[req_id] = new
        return new

    def relock(
        self, req_id: str, criterion: str, stl: str, decision: Decision, adr_id: str
    ) -> Requirement:
        """Replace a LOCKED requirement's text by a new decision; the old text goes to history."""
        old = self.get(req_id)
        _check_lock(req_id, decision)
        if old.status is not ReqStatus.LOCKED:
            raise RequirementError(f"{req_id} is a DRAFT: change it with draft, then lock")
        sha = content_sha256(criterion, stl)
        new = replace(
            old,
            criterion=criterion,
            stl=stl,
            revision=old.revision + 1,
            locked_sha256=sha,
            locked_by=adr_id,
            history=(*old.history, _entry(old)),
        )
        self.items[req_id] = new
        return new

    def effective(self, req_id: str) -> Requirement:
        """What the judge uses: always the book's text, never a worktree copy."""
        return self.get(req_id)

    def check(self, req_id: str, criterion: str, stl: str = "") -> CheckOutcome:
        """Compare a copy (e.g. the worktree's criteria.toml block) with the book."""
        req = self.get(req_id)
        same = req.sha256 == content_sha256(criterion, stl)
        if req.status is ReqStatus.DRAFT:
            reason = "matches the DRAFT" if same else "differs from the DRAFT (drafts never block)"
            return CheckOutcome(req_id, "PASS" if same else "FAIL", False, reason)
        if same and req.sha256 == req.locked_sha256:
            return CheckOutcome(req_id, "PASS", False, f"matches LOCKED revision {req.revision}")
        return CheckOutcome(
            req_id, "FAIL", True, f"changed after LOCK by {req.locked_by}: needs a new decision"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "c5t.decisions.requirements.v1",
            "requirements": [r.to_dict() for _, r in sorted(self.items.items())],
        }

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(canonical(self.to_dict()) + b"\n")
        replace_file(tmp, path)

    @classmethod
    def load(cls, path: Path) -> RequirementBook:
        if not path.exists():
            return cls()
        data = json.loads(path.read_text("utf-8"))
        if data.get("schema") != "c5t.decisions.requirements.v1":
            raise RequirementError(f"{path}: not a c5t requirements book")
        rows = [Requirement.from_dict(r) for r in data.get("requirements", ())]
        return cls({r.id: r for r in rows})


def _check_lock(req_id: str, decision: Decision) -> None:
    if not decision.accepted or req_id not in decision.locks:
        raise RequirementError(f"{req_id}: LOCK needs the owner's decision that names it")


def _entry(req: Requirement) -> dict[str, Any]:
    return {
        "revision": req.revision,
        "status": req.status.value,
        "sha256": req.sha256,
        "criterion": req.criterion,
        "stl": req.stl,
        "locked_by": req.locked_by,
    }
