"""Memory in the plan stage loop: read first, keep every lock, try and dead end, brake at three.

All through memory's own commands (``c5t-memory``, ``c5t-session``), never an import, and only
when the stage was opened with a memory config:

- first look: when a stage opens, memory's attention picks what it already holds on the
  question (a read-only ask, kept as the stage's first answer);
- every lock and unlock goes in as a decision item, VERIFIED with source ``decision`` only for
  a lock by the owner (the owner); an unlock says why;
- every judge run goes in: each PASS row as a VERIFIED ``judge`` item, each requirement that
  was not met as an UNVERIFIED dead end, and the run as one try at the stage (the plan's text
  is the try), pass or fail;
- before execution memory is asked whether this try may run: the same plan that already
  failed is refused, and after three failed tries the brake is on until the owner resets it
  (``c5t-session reset --intent stage:<id> --by owner``).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from c5t.core.hashing import canonical

from .errors import DecisionsError
from .plan_stage import Stage

MEMORY = "c5t.memory.store"
SESSION = "c5t.memory.store.session_cli"


def config(stage: Stage) -> str:
    return stage.state().get("memory_config", "")


def intent(stage: Stage) -> str:
    return f"stage:{stage.id}"


def _run(module: str, cfg: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (fixed module, argv, no shell)
        [sys.executable, "-m", module, "--config", cfg, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


def first_look(stage: Stage) -> dict[str, Any] | None:
    """Memory first: attention picks what memory holds on the stage's question."""
    cfg = config(stage)
    if not cfg:
        return None
    log = str(stage.path / "attention.jsonl")
    question = stage.state()["question"]
    return stage.ask("memory", ["c5t-memory", "--config", cfg, "attend", question, "--log", log])


def _add(stage: Stage, items: list[dict[str, Any]], name: str) -> int:
    cfg = config(stage)
    if not cfg or not items:
        return 0
    path = stage.path / name
    path.write_bytes(canonical({"items": items}) + b"\n")
    done = _run(MEMORY, cfg, "add", "--items", str(path))
    if done.returncode != 0:
        why = (done.stdout + done.stderr)[-500:]
        raise DecisionsError(f"memory did not take {name}: {why}")
    return len(items)


def _item(stage: Stage, suffix: str, kind: str, text: str, verified: str = "") -> dict[str, Any]:
    return {
        "id": f"PS-{stage.id}-{suffix}",
        "kind": kind,
        "text": text,
        "scope": stage.state().get("scope", ""),
        "status": "verified" if verified else "unverified",
        "source": verified or "plan_stage",
    }


def remember_lock(stage: Stage, row: dict[str, Any], by: str) -> int:
    turn = stage.state()["turns"]
    if row["status"] == "LOCKED":
        owner = by == stage.state()["opened_by"]
        text = f"{by} locked requirement {row['id']}: {row['criterion'].strip()}"
        item = _item(stage, f"{turn:03d}", "decision", text, "decision" if owner else "")
    else:
        text = f"{by} unlocked requirement {row['id']}: {row.get('unlock_reason', '')}"
        item = _item(stage, f"{turn:03d}", "decision", text)
    return _add(stage, [item], f"memory-lock-{turn:03d}.json")


def remember_judge(stage: Stage, verdict: dict[str, Any], judge_file: Path) -> dict[str, Any]:
    """The judge's rows as memory items, and the run as one try at the stage."""
    turn = stage.state()["turns"]
    items, failed = [], set()
    for n, row in enumerate(verdict["judged"]):
        where = f" on {row['source']}" if row.get("source") else ""
        text = f"{row['id']} {row['check']}{where}: {row['status'] or 'no verdict'}"
        if row["status"] == "PASS":
            items.append(_item(stage, f"{turn:03d}-{n}", "receipt", text, "judge"))
        else:
            failed.add(row["id"])
    for req in sorted(failed):
        items.append(_item(stage, f"{turn:03d}-dead-{req}", "dead_end", f"Not met: {req}"))
    added = _add(stage, items, f"memory-judge-{turn:03d}.json")
    tried = record_try(stage, verdict["met"], judge_file)
    return {"added": added, "try": tried}


def record_try(stage: Stage, met: bool, judge_file: Path) -> str:
    cfg = config(stage)
    if not cfg:
        return ""
    outcome = "pass" if met else "fail"
    done = _run(
        SESSION,
        cfg,
        "record",
        "--intent",
        intent(stage),
        "--diff-file",
        str(stage.path / "plan-draft.md"),
        "--outcome",
        outcome,
        "--error-file",
        str(judge_file),
        "--receipt",
        str(judge_file),
        "--agent",
        "judge",
    )
    if done.returncode not in (0, 1):
        raise DecisionsError(f"memory did not take the try: {done.stdout[-300:]}")
    return outcome


def may_try(stage: Stage) -> None:
    """Refuse a try memory blocks: the same failed plan again, or the brake after three."""
    cfg = config(stage)
    if not cfg:
        return
    done = _run(
        SESSION,
        cfg,
        "check",
        "--intent",
        intent(stage),
        "--diff-file",
        str(stage.path / "plan-draft.md"),
    )
    if done.returncode == 1:
        raise DecisionsError(f"memory blocks this try: {done.stdout.strip()[-400:]}")
    if done.returncode != 0:
        raise DecisionsError(f"memory could not check the try: {done.stdout[-300:]}")
