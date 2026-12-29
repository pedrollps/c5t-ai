"""Command line: `c5t-flows list | show | start | resume | answer | status`, JSON out.

Exit code: 0 when the run is done or waits for the owner's answer (WAITING), 1 when a step
FAILed, 3 when a step could not run or gave no verdict (ERROR, INDETERMINATE), 2 for a usage
problem. "status" in the output says the same.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.flows import runner
from c5t.flows.flowfile import FlowError, load, names
from c5t.flows.state import StateError


def _pairs(items: list[str]) -> dict[str, str]:
    bad = [i for i in items if "=" not in i]
    if bad:
        raise FlowError(f"expected name=value, got {', '.join(bad)}")
    return dict(i.split("=", 1) for i in items)


def _show(name: str) -> dict:
    f = load(name)
    return {
        "flow": f.name,
        "about": f.about,
        "params": f.params,
        "paths": f.paths,
        "steps": [
            {"step": s.id, "machine": s.machine, "kind": s.kind, "about": s.about} for s in f.steps
        ],
    }


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-flows", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the workflows there are")
    sub.add_parser("show", help="one workflow's steps and paths").add_argument("flow")
    s = sub.add_parser("start", help="start a workflow in a new run folder")
    s.add_argument("flow")
    s.add_argument("--run", type=Path, required=True, help="new folder for this run")
    s.add_argument("--root", type=Path, default=Path(), help="project root the paths start from")
    s.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    s.add_argument("--path", action="append", default=[], metavar="NAME=VALUE")
    for name, about in (("resume", "carry on after an answer"), ("status", "where a run stands")):
        sub.add_parser(name, help=about).add_argument("run", type=Path)
    a = sub.add_parser("answer", help="The owner answers the waiting question")
    a.add_argument("run", type=Path)
    a.add_argument("step")
    a.add_argument("value")
    a.add_argument("--by", required=True)
    a.add_argument("--reason", default="")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.cmd == "list":
            out: object = names()
        elif args.cmd == "show":
            out = _show(args.flow)
        elif args.cmd == "start":
            out = runner.start(
                args.flow, args.run, args.root, _pairs(args.param), _pairs(args.path)
            )
        elif args.cmd == "answer":
            out = runner.answer(args.run, args.step, args.value, args.by, args.reason)
        else:
            out = (runner.advance if args.cmd == "resume" else runner.status)(args.run)
    except (FlowError, StateError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    status = out.get("status") if isinstance(out, dict) else ""
    return {"FAIL": 1, "ERROR": 3, "INDETERMINATE": 3}.get(str(status), 0)
