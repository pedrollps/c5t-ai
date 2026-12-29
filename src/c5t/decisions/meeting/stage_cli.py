"""Command line for the plan stage chat: meeting, requirements, plan, execution (one per call).

stage open P1 --question "..." --by owner [--scope S] [--memory-config memory.toml] [--from P0]
stage say|note P1 --by qwen --text "..."        (notes go to memory UNVERIFIED if configured)
stage ask P1 --by luna -- c5t-check data.hash --input in.json     (read only, any step)
stage goto P1 requirements|meeting --by owner   (also how they step back)
stage req draft P1 R-OS --by qwen --criterion-file R-OS.toml
stage req why P1 R-OS --by luna --kind check --turn 3     (or --kind source --text "cite")
stage req why P1 R-OS --by owner --kind judgment --text "belt slip needs margin"
stage req lock|unlock P1 R-OS --by owner [--text why]
stage make-plan P1 --by owner       (only with a LOCKED requirement; writes plan-draft.md)
stage approve-plan P1 --by owner    (execution may start while the plan stays as approved)
stage execute P1 --by owner -- c5t-flows start physics-to-decision --run runs/1
stage work P1 --by owner --bridge codex --workdir REPO [--model M] [--run RUN]   (worker writes)
stage judge P1 --by owner           (each LOCKED requirement that names a check)
stage claim add P1 C1 --by qwen --mark sourced --text "..." --cite "Ogata 5th ed., p. 232"
stage claim add P1 C2 --by luna --mark checked --text "..." --turn 4
stage claim add P1 C3 --by qwen --mark extrapolated --text "..." --value 0.3 --unit s
        --rests-on C2 --sense units=5 --sense balance=6 --sense limits=7
stage claim confirm P1 C3 --by owner --turn 9    (real or lab data passed: now checked)
stage status P1
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import stage_handoff, stage_memory, stage_pager, stage_run, stage_work
from .errors import DecisionsError
from .plan_stage import Stage

Result = tuple[Any, int]


def _with_by(cmds: Any, name: str, help_text: str) -> argparse.ArgumentParser:
    parser = cmds.add_parser(name, help=help_text)
    parser.add_argument("stage")
    parser.add_argument("--by", required=True)
    return parser


def _req_parsers(cmds: Any) -> None:
    req = cmds.add_parser("req", help="requirements: draft, why, lock, unlock")
    acts = req.add_subparsers(dest="req_command", required=True)
    draft = _with_by(acts, "draft", "draft a requirement (or new text for a draft)")
    draft.add_argument("req")
    draft.add_argument("--criterion-file", required=True, help="the criterion as TOML")
    why = _with_by(acts, "why", "add a reason: source, check or judgment")
    why.add_argument("req")
    why.add_argument("--kind", required=True, choices=("source", "check", "judgment"))
    why.add_argument("--turn", type=int, default=0, help="the stage turn it comes from")
    why.add_argument("--text", default="")
    for name in ("lock", "unlock"):
        act = _with_by(acts, name, f"{name} a requirement (the stage owner only)")
        act.add_argument("req")
        act.add_argument("--text", default="", help="why (unlock)")


def _claim_parsers(cmds: Any) -> None:
    claim = cmds.add_parser("claim", help="claims marked sourced, checked or extrapolated")
    acts = claim.add_subparsers(dest="claim_command", required=True)
    add = _with_by(acts, "add", "keep a claim with its mark")
    add.add_argument("claim")
    add.add_argument("--mark", required=True, choices=("sourced", "checked", "extrapolated"))
    add.add_argument("--text", required=True)
    add.add_argument("--value", type=float)
    add.add_argument("--unit", default="")
    add.add_argument("--cite", default="", help="page or dataset (sourced)")
    add.add_argument("--turn", type=int, default=0, help="the search or check turn")
    add.add_argument("--rests-on", action="append", default=[], help="claim ids (extrapolated)")
    add.add_argument("--sense", action="append", default=[], help="units|balance|limits=TURN")
    confirm = _with_by(acts, "confirm", "real or lab data passed: extrapolated becomes checked")
    confirm.add_argument("claim")
    confirm.add_argument("--turn", type=int, required=True)


def add_parser(sub: Any) -> None:
    stage = sub.add_parser("stage", help="the plan stage chat: meeting to execution")
    cmds = stage.add_subparsers(dest="stage_command", required=True)
    op = _with_by(cmds, "open", "open a stage with the owner's question")
    op.add_argument("--question", required=True)
    op.add_argument("--scope", default="")
    op.add_argument("--memory-config", default="", help="memory.toml: notes go there unconfirmed")
    op.add_argument("--from", dest="from_stage", default="", help="start from this stage's notes")
    op.add_argument("--gate-root", default="", help="repo the judge gates before judging")
    for name in ("say", "note"):
        _with_by(cmds, name, f"{name} something in the stage").add_argument("--text", required=True)
    for name in ("ask", "execute"):
        cmds.add_parser(name, help=f"{name} a machine command").add_argument(
            "rest", nargs=argparse.REMAINDER, help="STAGE --by NAME -- COMMAND..."
        )
    goto = _with_by(cmds, "goto", "move to the meeting or to requirements (or back)")
    goto.add_argument("phase", choices=("meeting", "requirements"))
    _req_parsers(cmds)
    _claim_parsers(cmds)
    for name in ("make-plan", "approve-plan", "judge"):
        _with_by(cmds, name, name.replace("-", " "))
    work = _with_by(cmds, "work", "a coding worker writes the approved plan (Codex or agy)")
    work.add_argument("--bridge", required=True, choices=stage_work.BRIDGES)
    work.add_argument("--workdir", required=True, help="the worktree the worker writes in")
    work.add_argument("--model", default="")
    work.add_argument("--timeout", type=float, default=1800.0)
    work.add_argument("--run", default="", help="carry on in this run (plan signed)")
    cmds.add_parser("status", help="where the stage stands").add_argument("stage")


def _split(rest: list[str], name: str) -> tuple[argparse.Namespace, list[str]]:
    """``STAGE --by NAME -- COMMAND...``: the command after ``--`` keeps its own options."""
    if "--" not in rest:
        raise DecisionsError(f"stage {name} needs '--' before the command")
    cut = rest.index("--")
    head = argparse.ArgumentParser(prog=f"c5t-decisions stage {name}", exit_on_error=False)
    head.add_argument("stage")
    head.add_argument("--by", required=True)
    try:
        return head.parse_args(rest[:cut]), rest[cut + 1 :]
    except argparse.ArgumentError as exc:
        raise DecisionsError(str(exc)) from exc


def _open(root: Path, stage: Stage, args: argparse.Namespace) -> Any:
    start = Stage(root, args.from_stage) if args.from_stage else None
    opened = stage.open(
        args.question, args.by, args.scope, args.memory_config, start, args.gate_root
    )
    first = stage_memory.first_look(stage)
    paged = stage_pager.page(stage, args.question)
    return opened | ({"memory_first": first} if first else {}) | _paged(paged)


def _paged(paged: dict[str, Any] | None) -> dict[str, Any]:
    return {"pager": paged} if paged else {}


def _say(stage: Stage, args: argparse.Namespace) -> Any:
    return stage.say(args.by, args.text) | _paged(stage_pager.page(stage, args.text))


def _note(stage: Stage, args: argparse.Namespace) -> Any:
    row = {**stage.note(args.by, args.text), "memory": stage_handoff.save_new_notes(stage)}
    return row | _paged(stage_pager.page(stage, args.text))


def _req(stage: Stage, args: argparse.Namespace) -> Any:
    act = args.req_command
    if act == "draft":
        return stage.draft(args.req, args.by, Path(args.criterion_file).read_text("utf-8"))
    if act == "why":
        return stage.reason(args.req, args.by, args.kind, args.text, args.turn)
    row = (
        stage.lock(args.req, args.by)
        if act == "lock"
        else stage.unlock(args.req, args.by, args.text)
    )
    return row | {"memory": stage_memory.remember_lock(stage, row, args.by)}


def _sense(rows: list[str]) -> dict[str, int]:
    out = {}
    for row in rows:
        name, sep, turn = row.partition("=")
        if not sep or not turn.isdigit():
            raise DecisionsError(f"--sense takes NAME=TURN, got {row!r}")
        out[name] = int(turn)
    return out


def _claim(stage: Stage, args: argparse.Namespace) -> Any:
    if args.claim_command == "confirm":
        return stage.confirm(args.claim, args.by, args.turn)
    keys = ("by", "mark", "text", "value", "unit", "cite", "turn", "rests_on")
    claim = {"id": args.claim, **{k: getattr(args, k) for k in keys}}
    return stage.claim(claim | {"sense": _sense(args.sense)})


def _make_plan(stage: Stage, args: argparse.Namespace) -> Any:
    stage.make_plan(args.by)
    memory = stage_handoff.save_new_notes(stage)
    return {**stage.status(), **stage_handoff.write_handoff(stage), "memory": memory}


def _approve(stage: Stage, args: argparse.Namespace) -> Any:
    sha = stage_handoff.plan_sha256(stage)
    if not sha:
        raise DecisionsError("no plan-draft.md: make-plan writes it")
    return {**stage.approve_plan(args.by, sha), "plan_sha256": sha}


def _execute(stage: Stage, args: argparse.Namespace) -> Any:
    stage_memory.may_try(stage)  # the same failed plan, or three failed tries: refused
    return stage_run.execute(stage, args.by, args.argv)


def _judge(stage: Stage, args: argparse.Namespace) -> Any:
    verdict = stage_run.judge(stage, args.by)
    last = stage.path / "judge" / f"{stage.state()['turns']:03d}" / "judge.json"
    return verdict | {"memory": stage_memory.remember_judge(stage, verdict, last)}


STEPS: dict[str, Callable[[Stage, argparse.Namespace], Any]] = {
    "say": _say,
    "note": _note,
    "ask": lambda s, a: s.ask(a.by, a.argv),
    "execute": lambda s, a: _execute(s, a),
    "work": stage_work.work,
    "goto": lambda s, a: s.goto(a.phase, a.by),
    "req": _req,
    "claim": _claim,
    "make-plan": _make_plan,
    "approve-plan": _approve,
    "judge": lambda s, a: _judge(s, a),
    "status": lambda s, _a: {**s.status(), "out_of_date": stage_run.out_of_date(s)},
}


def run(root: Path, args: argparse.Namespace) -> Result:
    command = args.stage_command
    if command in ("ask", "execute"):
        parsed, args.argv = _split(args.rest, command)
        args.stage, args.by = parsed.stage, parsed.by
    stage = Stage(root, args.stage)
    if command == "open":
        return _open(root, stage, args), 0
    return STEPS[command](stage, args), 0
