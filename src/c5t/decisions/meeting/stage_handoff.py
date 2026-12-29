"""What the plan stage hands on: unconfirmed notes for memory, and the draft plan.

- Each note becomes one memory item, UNVERIFIED with source ``plan_stage`` (memory lets only
  the judge or a decision write VERIFIED), id ``PS-<stage>-<turn>``. Items hold the note
  only, never the conversation around it.
- Notes go to memory through memory's own command (``c5t-memory add``), never an import;
  each note is sent once and the stage remembers which were sent.
- The draft plan is built from the LOCKED requirements alone, each with its reasons; drafts,
  notes and machine answers are listed as context only. The planner writes the steps, and the
  plan still needs the owner's OK (``approve-plan``) before anything runs.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical, sha256_bytes

from .errors import DecisionsError
from .plan_stage import SOURCE, Stage

MEMORY_MODULE = "c5t.memory.store"


def item_id(stage: Stage, note: dict[str, Any]) -> str:
    return f"PS-{stage.id}-{note['n']:03d}"


def memory_items(stage: Stage, notes: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    data = stage.state()
    return [
        {
            "id": item_id(stage, note),
            "kind": "brainstorm",
            "text": note["text"],
            "scope": data.get("scope", ""),
            "status": "unverified",
            "source": SOURCE,
            "extra": {
                "stage": stage.id,
                "question": data["question"],
                "by": note["by"],
                "unconfirmed": True,
            },
        }
        for note in (stage.notes() if notes is None else notes)
    ]


def save_new_notes(stage: Stage) -> dict[str, Any]:
    """Send notes memory hasn't got yet; no memory config means nothing is sent."""
    data = stage.state()
    config = data.get("memory_config", "")
    sent = set(data.get("saved", []))
    new = [n for n in stage.notes() if item_id(stage, n) not in sent]
    if not config or not new:
        return {"sent": 0, "memory_config": config}
    items = memory_items(stage, new)
    batch = stage.path / "memory-batch.json"
    batch.write_bytes(canonical({"items": items}) + b"\n")
    done = subprocess.run(  # noqa: S603 (fixed module, argv, no shell)
        [sys.executable, "-m", MEMORY_MODULE, "--config", config, "add", "--items", str(batch)],
        capture_output=True,
        timeout=120,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0:
        raise DecisionsError(f"memory did not take the notes: {done.stderr.strip()[-500:]}")
    stage.remember_saved([i["id"] for i in items])
    return {"sent": len(items), "memory_config": config}


def write_handoff(stage: Stage) -> dict[str, Any]:
    """notes.json (all notes as memory items) and plan-draft.md, in the stage folder."""
    notes_path = stage.path / "notes.json"
    notes_path.write_bytes(canonical({"items": memory_items(stage)}) + b"\n")
    draft = stage.path / "plan-draft.md"
    draft.write_text(render_draft(stage), encoding="utf-8", newline="\n")
    return {"notes": str(notes_path), "plan_draft": str(draft)}


def plan_sha256(stage: Stage) -> str:
    """The plan as it stands; '' before make-plan wrote it."""
    path = stage.path / "plan-draft.md"
    return sha256_bytes(path.read_bytes()) if path.is_file() else ""


def _reason(r: dict[str, Any]) -> str:
    turn = f", turn {r['turn']}" if r.get("turn") else ""
    status = f", {r['status']}" if r.get("status") else ""
    return f"  - {r['kind']} ({r['by']}{turn}{status}): {r['text'] or '(the answer in that turn)'}"


def _locked_lines(rows: list[dict[str, Any]]) -> list[str]:
    lines = []
    for row in (r for r in rows if r["status"] == "LOCKED"):
        lines += [f"- {row['id']} (revision {row['revision']}, locked by {row['locked_by']})"]
        lines += [f"  ```toml\n  {row['criterion'].strip()}\n  ```"]
        lines += [_reason(r) for r in row["reasons"]]
    return lines


def _claim_lines(claims: list[dict[str, Any]]) -> list[str]:
    lines = ["", "## Claims, by mark (sourced, checked, extrapolated)", ""]
    for c in claims:
        why = f" ({'; '.join(c['why'])})" if c.get("why") else ""
        lines.append(f"- {c['id']} [{c['mark']}, {c['state']}]: {c['text']}{why}")
    return lines if claims else [*lines, "- none"]


def _context_lines(status: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    drafts = [r["id"] for r in rows if r["status"] != "LOCKED"]
    lines = ["", "## Still DRAFT, so not in the plan", ""]
    lines += [f"- {d}" for d in drafts] or ["- none"]
    lines += ["", "## Unconfirmed notes from the meeting (context, not requirements)", ""]
    lines += [f"- {n['text']} ({n['by']}, turn {n['n']})" for n in status["notes"]] or ["- none"]
    lines += ["", "## What the machines answered", ""]
    lines += [
        f"- {c['machine']}: `{' '.join(c['argv'])}` -> exit {c['exit']}"
        + (f", {c['status']}" if c["status"] else "")
        for c in status["calls"]
    ] or ["- nothing asked"]
    return lines


def render_draft(stage: Stage) -> str:
    status = stage.status()
    rows = list(stage.requirements().rows().values())
    lines = [
        f"# Plan (draft from plan stage {stage.id})",
        "",
        f"Question: {status['question']}",
        "",
        "## Locked requirements (the plan is built from these alone)",
        "",
        *_locked_lines(rows),
        *_claim_lines(list(stage.claims().rows().values())),
        *_context_lines(status, rows),
        "",
        "## Plan",
        "",
        "1. (the planner writes the steps from the locked requirements; the owner approves",
        "   the plan before anything runs, and the judge checks each locked requirement",
        "   afterwards)",
        "",
    ]
    return "\n".join(lines)


def load_notes(path: Path) -> list[dict[str, Any]]:
    """Notes a meeting starts from: the ``items`` of a stage's notes.json."""
    try:
        rows = json.loads(path.read_text("utf-8"))["items"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DecisionsError(f"{path}: not a plan stage notes.json ({exc})") from exc
    if any(r.get("source") != SOURCE or r.get("status") != "unverified" for r in rows):
        raise DecisionsError(f"{path}: every note must be an unverified plan-stage note")
    return [
        {"id": r["id"], "text": r["text"], "by": r.get("extra", {}).get("by", "")} for r in rows
    ]
