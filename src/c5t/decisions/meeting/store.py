"""Where the decisions piece keeps its state: one folder, outside the worktree.

    <root>/meetings/<meeting>.json     question, seats and every envelope, in order
    <root>/decisions/<meeting>.json    the owner's decision and its ADR number
    <root>/requirements.json           the requirement book (DRAFT and LOCKED)
    <root>/adr/ADR-NNNN.md             the decision records
    <root>/receipts.jsonl              the chained receipt log

Files are written whole through a temporary file and ``os.replace``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical
from c5t.core.replace import replace

from .decision import Decision
from .errors import DecisionsError
from .meeting import Meeting, Phase, ReceiptLookup
from .receipts import ReceiptLog
from .requirements import RequirementBook


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.receipts = ReceiptLog(root / "receipts.jsonl")

    @property
    def book_path(self) -> Path:
        return self.root / "requirements.json"

    def _meeting_path(self, meeting_id: str) -> Path:
        return self.root / "meetings" / f"{meeting_id}.json"

    def _decision_path(self, meeting_id: str) -> Path:
        return self.root / "decisions" / f"{meeting_id}.json"

    def create_meeting(self, meeting: Meeting) -> None:
        if self._meeting_path(meeting.id).exists():
            raise DecisionsError(f"meeting {meeting.id} already exists")
        self.save_meeting(meeting)

    def save_meeting(self, meeting: Meeting) -> None:
        write_json(self._meeting_path(meeting.id), meeting.to_dict())

    def load_meeting(self, meeting_id: str, lookup: ReceiptLookup | None = None) -> Meeting:
        meeting = Meeting.from_dict(read_json(self._meeting_path(meeting_id)), lookup)
        if self._decision_path(meeting_id).exists():
            meeting.phase = Phase.DECIDED
        return meeting

    def save_decision(self, decision: Decision, adr_number: int) -> None:
        path = self._decision_path(decision.meeting_id)
        if path.exists():
            raise DecisionsError(f"meeting {decision.meeting_id} is already decided")
        write_json(path, {"adr_number": adr_number, "decision": decision.to_dict()})

    def load_decision(self, meeting_id: str) -> tuple[Decision, int]:
        data = read_json(self._decision_path(meeting_id))
        return Decision.from_dict(data["decision"]), int(data["adr_number"])

    def load_book(self) -> RequirementBook:
        return RequirementBook.load(self.book_path)

    def save_book(self, book: RequirementBook) -> None:
        book.save(self.book_path)

    def write_adr(self, record_id: str, text: str) -> Path:
        path = self.root / "adr" / f"{record_id}.md"
        if path.exists() and path.read_text("utf-8") != text:
            raise DecisionsError(f"{record_id} already exists with other text")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(canonical(data) + b"\n")
    replace(tmp, path)


def read_json(path: Path) -> Any:
    if not path.exists():
        raise DecisionsError(f"{path} not found")
    try:
        return json.loads(path.read_text("utf-8"))
    except ValueError as exc:
        raise DecisionsError(f"{path}: not JSON ({exc})") from exc
