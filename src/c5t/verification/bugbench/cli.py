"""Command line: `c5t-bugbench list | task BUG | check BUG --diff FILE --author NAME | selftest`.

`check` prints one CheckResult as JSON and exits 0 whatever the status (2 on bad usage).
`selftest` prints one line per case and exits 1 when any case is off, so nothing uses the bench
while it is broken.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from . import bench as bench_mod
from . import selftest
from .result import CheckResult, InputError, Status, ToolMissingError


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="c5t-bugbench", description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=bench_mod.BENCH, help="the FX-BUG folder")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="bug ids and their red tests")
    sub.add_parser("task", help="the text a worker gets").add_argument("bug")
    chk = sub.add_parser("check", help="judge a diff")
    chk.add_argument("bug")
    chk.add_argument("--diff", required=True, help="diff file, or - for stdin")
    chk.add_argument("--author", required=True, help="who wrote the diff (agent name)")
    chk.add_argument("--state", type=Path, help="folder that remembers failed tries")
    chk.add_argument("--criteria-lock", help="sha256:<hex> of criteria.toml as the owner locked it")
    sub.add_parser("selftest", help="every fix PASS, every mutant FAIL")
    return ap


def _check(args: argparse.Namespace) -> CheckResult:
    diff = sys.stdin.read() if args.diff == "-" else Path(args.diff).read_text("utf-8")
    bench = bench_mod.Bench(root=args.root, state=args.state, criteria_lock=args.criteria_lock)
    try:
        return bench_mod.check(bench, args.bug, diff, args.author)
    except ToolMissingError as exc:
        return CheckResult(None, "", Status.FAIL, {}, f"tool_missing: {exc}")
    except InputError as exc:
        return CheckResult(None, "", Status.FAIL, {"bug": args.bug}, f"input error: {exc}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "list":
            print(json.dumps(bench_mod.Bench(root=args.root).criteria().bugs, indent=1))
        elif args.command == "task":
            print(bench_mod.task_text(bench_mod.Bench(root=args.root), args.bug), end="")
        elif args.command == "check":
            print(json.dumps(_check(args).to_dict(), sort_keys=True))
        else:
            lines = selftest.run(args.root)
            for line in lines:
                print(json.dumps(asdict(line) | {"ok": line.ok}, sort_keys=True))
            return 0 if all(line.ok for line in lines) else 1
    except (InputError, OSError) as exc:
        print(f"c5t-bugbench: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
