"""Command line: `c5t-writing-human check | calibrate | revise | guide | rules`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.verification.packs.writing.human import calibrate, guide, revise, vale_rules
from c5t.verification.packs.writing.human.check import check
from c5t.verification.packs.writing.human.profile import load
from c5t.verification.packs.writing.inputs import result
from c5t.verification.packs.writing.result import BadInputError, Status, ToolMissingError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-writing-human", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check one draft; JSON result")
    c.add_argument("draft", type=Path)
    c.add_argument(
        "--profile", default="fiction", help="fiction, technical, or a calibrated profile file"
    )
    k = sub.add_parser("calibrate", help="measure the owner's texts and write a calibrated profile")
    k.add_argument("texts", type=Path, nargs="+")
    k.add_argument("--profile", default="fiction")
    k.add_argument("--out", type=Path, required=True)
    k.add_argument("--margin", type=float, default=0.25)
    r = sub.add_parser(
        "revise", help="send-back loop: ... -- WORKER COMMAND (needs {draft}; may use {reasons})"
    )
    r.add_argument("draft", type=Path)
    r.add_argument("--profile", default="fiction")
    r.add_argument("--folder", type=Path, required=True, help="where each try's reasons are kept")
    r.add_argument("--tries", type=int, default=3)
    sub.add_parser("guide", help="print the worker's writing guide").add_argument(
        "--profile", default="fiction"
    )
    sub.add_parser("rules", help="rewrite the Vale rules from the lexicon").add_argument(
        "--check-only", action="store_true"
    )
    return p


def _run(args: argparse.Namespace, worker: list[str]) -> object:
    if args.cmd == "check":
        return check(args.draft.read_text("utf-8"), load(args.profile)).to_dict()
    if args.cmd == "calibrate":
        return {
            "written": str(
                calibrate.calibrate(args.texts, load(args.profile), args.out, args.margin)
            )
        }
    if args.cmd == "revise":
        return revise.revise(worker, args.draft, load(args.profile), args.folder, args.tries)
    if args.cmd == "guide":
        return guide.render(load(args.profile))
    return (
        {"stale": vale_rules.stale()}
        if args.check_only
        else {"written": [str(p) for p in vale_rules.write()]}
    )


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cut = argv.index("--") if "--" in argv else len(argv)
    args = _parser().parse_args(argv[:cut])
    try:
        out = _run(args, argv[cut + 1 :])
    except ToolMissingError as exc:
        out = result(
            Status.FAIL, None, f"tool_missing: {exc}", {"check": "writing.human"}
        ).to_dict()
    except (BadInputError, OSError, UnicodeDecodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(out if isinstance(out, str) else json.dumps(out, indent=1))
    return 1 if isinstance(out, dict) and out.get("stale") else 0
