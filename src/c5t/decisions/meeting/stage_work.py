"""A worker run from an approved plan stage: the plan goes to a harness run, the worker writes.

``stage work P1 --by owner --bridge codex|agy --workdir DIR`` runs only while the stage is in
execution with the plan its owner approved, memory lets this try run, and ``--by`` is the owner.
Through the other machines' own commands, never an import:

1. ``c5t-core run new`` makes a run folder under ``work/`` in the stage (intent ``stage:<id>``);
2. ``c5t-harness plan set`` copies the stage's plan into it (the same bytes they approved);
3. ``c5t-harness plan ok --by <owner>``: their OK of that plan, given now by their own command. Once
   an approval method is registered (Windows Hello, the account prompt or a key: the harness
   decides which) a name alone is refused, so the step stops here and passes on the harness's
   own words on how to sign; ``stage work ... --run RUN`` then carries on. This file never
   talks to an approval method itself, so a change of method needs no change here;
4. ``c5t-harness run <bridge> --mode write --plan-folder RUN``: the worker writes in the
   worktree under the scope hook, with the plan as its prompt, under the worker's caps.

The result, the worker's receipt and the run folder are kept on the turn; ``stage judge`` comes
next, as after ``execute``, and records the try in memory.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from c5t.core import caps

from . import stage_handoff, stage_memory
from .errors import DecisionsError
from .plan_stage import Stage

CORE = "c5t.core"
HARNESS = "c5t.execution.harness"
BRIDGES = ("codex", "agy")


def _call(module: str, args: list[str], kind: str = "check") -> dict[str, Any]:
    done = caps.run(kind, [sys.executable, "-m", module, *args])
    try:
        out = json.loads(done.stdout) if done.stdout.strip() else {}
    except ValueError:
        out = {"text": done.stdout[-2000:]}
    return {"exit": done.returncode, "cap": done.cap, "out": out, "err": done.stderr[-2000:]}


def _new_run(stage: Stage) -> Path:
    root = stage.path / "work"
    args = ["run", "new", "--runs-dir", str(root), "--intent", stage_memory.intent(stage)]
    made = _call(CORE, args)
    if made["exit"] != 0 or "path" not in made["out"]:
        raise DecisionsError(f"c5t-core could not make a run folder: {made['err'] or made['out']}")
    return Path(str(made["out"]["path"]))


def _plan_ok(stage: Stage, run: Path, by: str) -> dict[str, Any] | None:
    """The plan in the run folder with their OK, or what they still has to do (sign it)."""
    plan = stage.path / "plan-draft.md"
    put = _call(HARNESS, ["plan", "set", str(run), "--file", str(plan)])
    if put["exit"] != 0:
        raise DecisionsError(f"the plan could not be set: {put['out'] or put['err']}")
    ok = _call(HARNESS, ["plan", "ok", str(run), "--by", by])
    if ok["exit"] == 0:
        return None
    why = ok["out"].get("problems") or [ok["err"]]
    return {
        "waiting": "plan OK",
        "why": why,
        "next": f"sign the plan in {run} as the harness says above, then stage work --run {run}",
    }


def work(stage: Stage, args: Any) -> dict[str, Any]:
    owner = stage.state()["opened_by"]
    if args.by != owner:
        raise DecisionsError(f"only {owner}, who opened the stage and OK'd its plan, starts work")
    stage.ready_to_execute(stage_handoff.plan_sha256(stage))
    stage_memory.may_try(stage)
    if args.bridge not in BRIDGES:
        raise DecisionsError(f"bridge must be one of {BRIDGES}")
    run = Path(args.run) if args.run else _new_run(stage)
    if not args.run:
        waiting = _plan_ok(stage, run, args.by)
        if waiting:
            return stage.record("work", args.by, "plan OK needed", run=str(run), **waiting)
    argv = [
        "run",
        args.bridge,
        "--workdir",
        str(Path(args.workdir).resolve()),
        "--run-dir",
        str(run / "worker"),
        "--plan-folder",
        str(run),
        "--prompt-file",
        str(run / "plan.md"),
        "--mode",
        "write",
        "--intent",
        stage_memory.intent(stage),
        "--timeout",
        str(args.timeout),
    ]
    if args.model:
        argv += ["--model", args.model]
    done = _call(HARNESS, argv, kind="worker")
    status = "INDETERMINATE" if done["cap"] else str(done["out"].get("status", ""))
    return stage.record(
        "work",
        args.by,
        f"{args.bridge} worked on the plan",
        run=str(run),
        exit=done["exit"],
        status=status,
        receipt=done["out"].get("receipt"),
        cap=done["cap"],
        problems=done["out"].get("problems", []),
    )
