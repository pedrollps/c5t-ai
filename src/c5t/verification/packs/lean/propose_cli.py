"""Command line for worker Lean proofs: print the task, or check a proposed proof file.

  c5t-lean-propose task --claim ID [--registry F] [--project DIR]
  c5t-lean-propose check --claim ID --file proposal.lean --author NAME [--backend B] [--timeout S]

`check` prints one JSON object (status, reason, receipt) and exits 0 on PASS, 1 otherwise,
2 on bad input. It never writes into the proofs folder.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import proposal, registry
from .backends import BACKENDS
from .result import BadInputError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-lean-propose")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("task", "check"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--claim", required=True)
        cmd.add_argument("--registry", type=Path, default=registry.DEFAULT_REGISTRY)
        cmd.add_argument("--project", type=Path, default=registry.DEFAULT_PROJECT)
    chk = sub.choices["check"]
    chk.add_argument("--file", type=Path, required=True)
    chk.add_argument("--author", required=True)
    chk.add_argument("--backend", choices=BACKENDS, default="auto")
    chk.add_argument("--timeout", type=float, default=1800.0)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        claims = registry.load(args.registry)
        if args.claim not in claims:
            raise BadInputError(f"no claim {args.claim}")
        claim = claims[args.claim]
        if args.command == "task":
            sys.stdout.write(proposal.task_text(claim, args.project))
            return 0
        text = args.file.read_text("utf-8")
        result = proposal.check(claim, text, args.author, args.project, args.backend, args.timeout)
    except (BadInputError, OSError) as exc:
        sys.stdout.write(json.dumps({"error": str(exc)}) + "\n")
        return 2
    sys.stdout.write(json.dumps(dataclasses.asdict(result), indent=2, default=str) + "\n")
    return 0 if result.status.value == "PASS" else 1
