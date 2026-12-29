"""Command line: `c5t-trace worst TRACE --rule RULE [--rrd OUT]` says where the rule breaks."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from . import from_result, recording, worst


def _from_result(args: argparse.Namespace) -> int:
    try:
        result = json.loads(args.result.read_text("utf-8"))
        out = from_result.record(result, args.base or args.result.parent, args.rrd)
    except (OSError, ValueError, KeyError, recording.RerunMissingError) as exc:
        out = {"ok": False, "problem": str(exc)}
    print(json.dumps(out))
    return 0 if out.get("ok") else 2


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="c5t-trace", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worst", help="find the worst point; optionally save a Rerun recording")
    w.add_argument("trace", type=Path)
    w.add_argument("--rule", type=Path, required=True, help="TOML with a [rule] table")
    w.add_argument("--rrd", type=Path, help="write a Rerun recording here")
    r = sub.add_parser("from-result", help="Rerun recording from a pack check's JSON result")
    r.add_argument("result", type=Path, help="the check's JSON output")
    r.add_argument("--base", type=Path, help="folder the evidence paths are relative to")
    r.add_argument("--rrd", type=Path, required=True)
    args = p.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd == "from-result":
        return _from_result(args)
    try:
        rows = worst.read_trace(args.trace)
        rule = tomllib.loads(args.rule.read_text("utf-8"))["rule"]
        found = worst.find(rows, rule)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "problem": str(exc)}))
        return 2
    out = {"ok": True, "t": found.t, "margin": found.margin, "label": found.label}
    if args.rrd:
        try:
            out["rrd"] = str(args.rrd)
            out["columns"] = recording.write(rows, found, args.rrd, args.trace.stem)
        except recording.RerunMissingError as exc:
            out.update(rrd=None, note=str(exc))
    print(json.dumps(out))
    return 0
