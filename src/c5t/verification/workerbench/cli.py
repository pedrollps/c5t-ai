"""Command line: c5t-workerbench run (one worker over FX-BUG) and compare (all logs in a folder)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from c5t.verification.workerbench import compare


def parser() -> argparse.ArgumentParser:
    """Arguments of both commands."""
    top = argparse.ArgumentParser(prog="c5t-workerbench", description=__doc__)
    sub = top.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one worker (an Inspect model name) over the bugs")
    run.add_argument("--model", required=True, help="e.g. openai-api/c5t/auto (the gateway)")
    run.add_argument("--bugs", default="", help="comma-separated ids; all when empty")
    run.add_argument("--log-dir", type=Path, default=Path(".c5t/workerbench"))
    run.add_argument("--criteria-lock", default="", help="sha256:<hex> the owner locked")
    cmp_ = sub.add_parser("compare", help="compare every eval log in a folder")
    cmp_.add_argument("--log-dir", type=Path, default=Path(".c5t/workerbench"))
    cmp_.add_argument("--markdown", action="store_true")
    return top


def main(argv: list[str] | None = None) -> int:
    """Exit 0, or 2 when compare finds no logs."""
    args = parser().parse_args(argv)
    if args.command == "run":
        from inspect_ai import eval as inspect_eval  # heavy import, run only

        from c5t.verification.workerbench.task import fx_bug

        logs = inspect_eval(
            fx_bug(bugs=args.bugs, criteria_lock=args.criteria_lock),
            model=args.model,
            log_dir=str(args.log_dir),
            display="none",
        )
        print(json.dumps([compare.summarize(log) for log in logs], indent=1))
        return 0
    rows = compare.compare(args.log_dir)
    if not rows:
        print(json.dumps({"error": f"no eval logs in {args.log_dir}"}))
        return 2
    print(compare.markdown(rows) if args.markdown else json.dumps(rows, indent=1))
    return 0
