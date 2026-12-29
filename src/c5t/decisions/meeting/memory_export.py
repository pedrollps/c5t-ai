"""Hand a decision to the F4 memory piece as items in its ``items.json`` shape.

Only the owner's accepted decision becomes VERIFIED with ``source`` decision (the memory piece
lets only judge and decision write VERIFIED); any other record goes in UNVERIFIED as a note.
Each locked requirement becomes its own VERIFIED item, so memory can answer "what is the
overshoot limit?" by id. Item text holds no meeting conversation, only the outcome.
"""

from __future__ import annotations

from typing import Any

from .adr import adr_id
from .decision import DEFER, Decision
from .meeting import Meeting
from .requirements import RequirementBook


def memory_items(
    number: int, meeting: Meeting, decision: Decision, book: RequirementBook, scope: str = ""
) -> list[dict[str, Any]]:
    record = adr_id(number)
    verified = decision.accepted
    outcome = (
        "deferred"
        if decision.choice == DEFER
        else f"{decision.choice}: {meeting.options[decision.choice].option.title}"
    )
    items = [
        _item(
            record,
            "decision",
            f"{record}: {meeting.question} Decision: {outcome}. {decision.reason}",
            scope,
            verified,
            {"meeting": meeting.id, "approver": decision.approver.value},
        )
    ]
    for req_id in decision.locks:
        req = book.get(req_id)
        text = f"{req.id} (LOCKED by {record}): {' '.join(req.criterion.split())}"
        extra = {"sha256": req.sha256, "revision": req.revision, "locked_by": record}
        if req.stl:
            extra["stl"] = req.stl
        items.append(_item(req.id, "requirement", text, scope, verified, extra))
    return items


def _item(
    item_id: str, kind: str, text: str, scope: str, verified: bool, extra: dict[str, Any]
) -> dict[str, Any]:
    return {
        "id": item_id,
        "kind": kind,
        "text": text,
        "scope": scope,
        "status": "verified" if verified else "unverified",
        "source": "decision" if verified else "note",
        "commit": None,
        "files": [],
        "error_fp": None,
        "diff": None,
        "superseded_by": None,
        "extra": extra,
    }
