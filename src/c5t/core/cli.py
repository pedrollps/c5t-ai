"""Command line for the shared core: call logs, token totals, run folders, project status.

  c5t-core calls verify FILE                    chain + schema problems, exit 1 if any
  c5t-core calls last-hash FILE                 the hash the judge's receipt anchors
  c5t-core calls tokens FILE... [--by agent|model|role|intent|run]
  c5t-core run new [--root DIR] [--runs-dir DIR] [--intent ID] [--criteria FILE]
  c5t-core run show ID [--root DIR] [--runs-dir DIR]
  c5t-core status --json [--root DIR] [--runs-dir DIR]   short state for the router

Exit codes: 0 = fine, 1 = problems found, 2 = bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import call_log, call_schema, status, tokens
from .run_folder import RunError, RunFolder, runs_root


def _print(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def cmd_calls_verify(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        _print({"ok": False, "problems": [f"no such file: {args.file}"]})
        return 1
    problems = call_schema.check_file(args.file)
    _print({"ok": not problems, "problems": problems})
    return 1 if problems else 0


def cmd_calls_last_hash(args: argparse.Namespace) -> int:
    _print({"file": str(args.file), "last_hash": call_log.last_hash(args.file)})
    return 0


def cmd_calls_tokens(args: argparse.Namespace) -> int:
    missing = [str(f) for f in args.files if not f.is_file()]
    if missing:
        _print({"ok": False, "problems": [f"no such file: {m}" for m in missing]})
        return 1
    _print({"by": args.by, "totals": tokens.from_files(args.files, args.by)})
    return 0


def cmd_run_new(args: argparse.Namespace) -> int:
    root = runs_root(args.root, args.runs_dir)
    run = RunFolder.create(root, args.intent, args.criteria)
    _print({"id": run.id, "path": str(run.path)})
    return 0


def cmd_run_show(args: argparse.Namespace) -> int:
    try:
        run = RunFolder.open(runs_root(args.root, args.runs_dir), args.id)
        _print({"path": str(run.path), **run.state()})
    except RunError as exc:
        _print({"ok": False, "problems": [str(exc)]})
        return 1
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _print(status.status(args.root, args.runs_dir))
    return 0


def _where(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="the worktree")
    parser.add_argument("--runs-dir", help="run folders (default C5T_RUNS_DIR or .c5t/runs)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-core", description="c5t shared core")
    top = parser.add_subparsers(dest="group", required=True)
    calls = top.add_parser("calls", help="call logs (c5t.call.v1)").add_subparsers(
        dest="action", required=True
    )
    verify = calls.add_parser("verify", help="check chain and schema")
    verify.add_argument("file", type=Path)
    verify.set_defaults(func=cmd_calls_verify)
    last = calls.add_parser("last-hash", help="hash of the newest line")
    last.add_argument("file", type=Path)
    last.set_defaults(func=cmd_calls_last_hash)
    tok = calls.add_parser("tokens", help="token totals")
    tok.add_argument("files", type=Path, nargs="+")
    tok.add_argument("--by", choices=tokens.GROUPS, default="agent")
    tok.set_defaults(func=cmd_calls_tokens)
    runs = top.add_parser("run", help="run folders").add_subparsers(dest="action", required=True)
    new = runs.add_parser("new", help="create a run folder")
    _where(new)
    new.add_argument("--intent")
    new.add_argument("--criteria", type=Path)
    new.set_defaults(func=cmd_run_new)
    show = runs.add_parser("show", help="state of one run")
    show.add_argument("id")
    _where(show)
    show.set_defaults(func=cmd_run_show)
    stat = top.add_parser("status", help="short project state")
    stat.add_argument("--json", action="store_true", required=True)
    _where(stat)
    stat.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code
