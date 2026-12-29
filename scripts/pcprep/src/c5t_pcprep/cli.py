"""Command line for PC prep: `check` lists what the PC has; `walk` goes through the checklist."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import inventory, walker

MARK = {"found": "ok  ", "missing": "--  ", "partly": "part", "look": "look"}
WORDS = {
    "approved": "already approved",
    "needs-yes": "needs your yes",
    "check-only": "should be there",
}


def _table(rows: list[inventory.Row]) -> str:
    lines = []
    for row in rows:
        lines.append(f"[{MARK[row.state]}] {row.name}  ({WORDS[row.approval]})")
        lines.append(f"       {row.detail}")
    missing = [r.name for r in rows if r.state in ("missing", "partly")]
    lines.append("")
    lines.append(f"{len(rows) - len(missing)} of {len(rows)} there or to look at by hand.")
    return "\n".join(lines)


def cmd_check(args: argparse.Namespace) -> int:
    rows = inventory.check(inventory.load_items(args.items), args.python)
    if args.json:
        print(json.dumps(inventory.as_json(rows), indent=2))
    else:
        print(_table(rows))
    return 0


def cmd_walk(args: argparse.Namespace) -> int:
    values = {"staging": str(args.staging), "packs_python": args.packs_python}
    steps = walker.load_steps(args.steps)
    if not args.do:
        print("\n".join(walker.plan(steps, values)))
        print("\nNothing was run. Add --do to walk it, asking before every change.")
        return 0

    def pc_check() -> int:
        print(_table(inventory.check(inventory.load_items(), args.packs_python)))
        return 0

    walk = walker.Walk(steps, values, args.state, builtins={"pc-check": pc_check})
    progress = walk.go()
    return 0 if all(progress.get(s["id"]) in ("done", "skipped") for s in steps) else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-pcprep", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="list what the PC already has (changes nothing)")
    check.add_argument("--python", help="the Python whose packages to check (packs venv)")
    check.add_argument("--items", type=Path, help="another items file (default: built in)")
    check.add_argument("--json", action="store_true")
    check.set_defaults(func=cmd_check)
    walk = sub.add_parser("walk", help="go through PC-CHECKLIST.md (prints only without --do)")
    walk.add_argument("--staging", type=Path, default=Path("."), help="the c5t staging folder")
    walk.add_argument("--packs-python", default=sys.executable, help="the packs' own Python")
    walk.add_argument("--state", type=Path, default=Path.home() / ".c5t" / "pcprep" / "walk.json")
    walk.add_argument("--steps", type=Path, help="another steps file (default: built in)")
    walk.add_argument("--do", action="store_true", help="really walk it, asking at each change")
    walk.set_defaults(func=cmd_walk)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(sys.argv[1:] if argv is None else argv)
    return int(args.func(args))
