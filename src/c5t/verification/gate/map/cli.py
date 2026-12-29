"""Command line for the file map: build MAP.md, or check it as a gate step.

  c5t-map write [ROOT]    build ROOT/MAP.md (files without a job line are marked in it)
  c5t-map check [ROOT]    exit 1 when a .py has no job line or MAP.md is stale
  c5t-map missing [ROOT]  list the .py files without a job line

Exit codes: 0 = fine, 1 = problems found, 2 = bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import check


def _print(obj: object) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="c5t-map", description="c5t file map")
    parser.add_argument("action", choices=("write", "check", "missing"))
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args(argv)
    args.root = args.root or Path.cwd()
    if not args.root.is_dir():
        _print({"ok": False, "problems": [f"not a folder: {args.root}"]})
        return 2
    if args.action == "write":
        _print({"written": str(check.write(args.root))})
        return 0
    result = check.run(args.root)
    missing = [{"file": f, "why": why} for f, why in result.missing]
    if args.action == "missing":
        _print({"files": result.files, "missing": missing})
        return 1 if missing else 0
    _print({"ok": result.ok, "files": result.files, "stale_map": result.stale, "missing": missing})
    return 0 if result.ok else 1
