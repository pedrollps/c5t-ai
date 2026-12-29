"""The c5t-pop command: where the fixed files go, whether a path is safe, and capped runs."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import limits as lim
from .mounts import shared_reason
from .places import places, problems
from .runner import Options, run


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-pop")
    sub = p.add_subparsers(dest="cmd", required=True)
    where = sub.add_parser("where", help="the fixed folders and whether each is on a Linux disk")
    where.add_argument("--worktree", type=Path)
    check = sub.add_parser("check-path", help="exit 2 when the path is on a Windows-shared disk")
    check.add_argument("path", type=Path)
    r = sub.add_parser("run", help="run a command with limits; prints a JSON record")
    r.add_argument("--worktree", type=Path, required=True)
    r.add_argument("--memory", default="0", help="tree memory cap, e.g. 8G (systemd way)")
    r.add_argument("--tasks", type=int, default=0)
    r.add_argument("--cpu-seconds", type=int, default=0)
    r.add_argument("--file-size", default="0")
    r.add_argument("--timeout", type=float, default=1800.0)
    r.add_argument("--no-systemd", action="store_true", help="rlimits only")
    r.add_argument("--bwrap", action="store_true", help="also sandbox with bubblewrap")
    r.add_argument("--writable", type=Path, action="append", default=[])
    r.add_argument("--out", type=Path, default=Path("run.out"))
    r.add_argument("--err", type=Path, default=Path("run.err"))
    r.add_argument("argv", nargs=argparse.REMAINDER)
    return p


def _run(a: argparse.Namespace) -> int:
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if not argv:
        print("c5t-pop run: give the command after --", file=sys.stderr)
        return 2
    bad = problems(places(), a.worktree)
    if bad:
        print(json.dumps({"refused": bad}, indent=2))
        return 2
    limits = lim.Limits(
        lim.parse_size(a.memory), a.tasks, a.cpu_seconds, lim.parse_size(a.file_size)
    )
    opts = Options(
        a.worktree.resolve(), limits, a.timeout, False if a.no_systemd else None, a.bwrap,
        tuple(p.resolve() for p in a.writable),
    )  # fmt: skip
    rec = run(argv, opts, a.out, a.err)
    print(json.dumps(rec.as_dict(), indent=2))
    return 2 if rec.error or rec.timed_out else (rec.exit_code or 0)


def main(argv: Sequence[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if a.cmd == "where":
        p = places()
        print(json.dumps({"places": p.as_dict(), "problems": problems(p, a.worktree)}, indent=2))
        return 2 if problems(p, a.worktree) else 0
    if a.cmd == "check-path":
        reason = shared_reason(a.path)
        print(reason or f"{a.path}: on a Linux disk")
        return 2 if reason else 0
    return _run(a)


if __name__ == "__main__":
    raise SystemExit(main())
