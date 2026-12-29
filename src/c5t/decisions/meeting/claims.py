"""Claims for receipt v2 and Anexo A, one per locked requirement.

The real receipt v2 schema lives in the judge on the PC (Step 1, item 3). The plan lists
its fields: claim_id, claim, layer, method, tool version, the hashes of the input, of the
criterion and of the toolchain, the command that reproduces it, and the origin of the
number. This module fills those fields from a decision; the PC session maps the names onto
the real schema (README, check 2).
"""

from __future__ import annotations

import platform
from typing import Any

from c5t.core.hashing import sha256_bytes, sha256_json

from .adr import adr_id
from .decision import Decision
from .meeting import Meeting
from .requirements import RequirementBook

TOOL = "c5t-decisions"


def claims(
    number: int,
    meeting: Meeting,
    decision: Decision,
    book: RequirementBook,
    adr_text: str,
    version: str,
) -> list[dict[str, Any]]:
    record = adr_id(number)
    meeting_sha = sha256_json(meeting.to_dict())
    toolchain_sha = sha256_json(
        {"tool": TOOL, "version": version, "python": platform.python_version()}
    )
    rows = []
    for req_id in decision.locks:
        req = book.get(req_id)
        rows.append(
            {
                "claim_id": f"{record}/{req.id}",
                "claim": f"{req.id} is LOCKED at revision {req.revision} by {record}",
                "layer": "decision",
                "method": "f3-meeting-cycle",
                "tool": TOOL,
                "tool_version": version,
                "input_sha256": meeting_sha,
                "criterion_sha256": req.sha256,
                "toolchain_sha256": toolchain_sha,
                "record_sha256": sha256_bytes(adr_text.encode()),
                "reproduce": f"{TOOL} check {req.id} --criterion-file <criteria block>",
                "number_origin": f"decision:{record}:{decision.approver.value}",
                "verdict": "PASS" if decision.accepted else "INDETERMINATE",
            }
        )
    return rows
