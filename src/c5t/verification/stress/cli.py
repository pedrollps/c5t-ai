"""The `c5t-stress` command: load case files, run them in order, write the report, exit."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from c5t.verification.stress import report, swap
from c5t.verification.stress.cases import CaseError, load_cases
from c5t.verification.stress.meta import run_meta
from c5t.verification.stress.stages import PROFILES, overall, run_all
from c5t.verification.stress.verdict import Status

EXIT = {Status.PASS: 0, Status.FAIL: 1, Status.INDETERMINATE: 3}


def _swap(cases: list, args: argparse.Namespace) -> int:
    try:
        sides = swap.load_sides(args.swap)
    except (OSError, ValueError) as exc:
        print(f"c5t-stress: {exc}")
        return 2
    out = swap.compare(cases, args.root, sides)
    print(json.dumps(out, indent=1))
    return EXIT[Status(out["verdict"])]


def main(argv: list[str] | None = None) -> int:
    """Exit 0 PASS, 1 FAIL, 3 INDETERMINATE (a required stage could not run), 2 bad input."""
    ap = argparse.ArgumentParser(prog="c5t-stress")
    ap.add_argument("--cases", type=Path, default=Path("cases"), help="folder of *.toml")
    ap.add_argument("--root", type=Path, default=Path.cwd(), help="repo root for {root}")
    ap.add_argument("--profile", choices=sorted(PROFILES), default="quick")
    ap.add_argument("--out", type=Path, default=Path(".c5t/stress/last"))
    ap.add_argument(
        "--meta",
        action="store_true",
        help="swap the tools for an always-PASS fake; every bad case must catch it",
    )
    ap.add_argument("--swap", type=Path, help="sides file: run the cases on both sides (rule 18)")
    ap.add_argument("--tool", action="append", default=[], help="only cases for this tool")
    args = ap.parse_args(argv)
    try:
        cases = load_cases(sorted(args.cases.glob("*.toml")))
    except (CaseError, OSError) as exc:
        print(f"c5t-stress: {exc}")
        return 2
    if args.tool:
        cases = [c for c in cases if c.tool in args.tool]
    if args.swap:
        return _swap(cases, args)
    if args.meta:
        out = run_meta(cases, args.root)
        print(json.dumps(out, indent=1))
        return EXIT[Status(out["verdict"])]
    results = run_all(cases, args.root, args.profile)
    verdict = overall(results, args.profile)
    md = report.write(results, verdict, args.profile, args.out)
    print(f"c5t stress {args.profile}: {verdict} ({len(results)} cases), report {md}")
    return EXIT[verdict]
