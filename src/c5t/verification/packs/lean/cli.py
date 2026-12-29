"""Command line: c5t-lean-check runs one check; c5t-lean-locks prints the statement hashes.

``c5t-lean-check <check_id> --input <file.json | ->`` or ``--claim ID`` (repeatable)
prints the CheckResult as one JSON object and exits 0 whatever the status. A usage
problem (unknown check, unreadable or invalid JSON) exits 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from c5t.core.check_input import read_input

from . import registry
from .checks import CHECKS
from .result import BadInputError


def _check_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-lean-check", description=__doc__)
    parser.add_argument("check_id", help=f"one of: {', '.join(sorted(CHECKS))}")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", help="JSON file, or - for stdin")
    source.add_argument("--claim", action="append", help="claim id from the registry")
    parser.add_argument("--backend", default="auto", help="auto, lake or leaninteract")
    return parser


def check_main(argv: Sequence[str] | None = None) -> int:
    args = _check_parser().parse_args(argv)
    if args.check_id not in CHECKS:
        print(f"unknown check {args.check_id!r}; known: {sorted(CHECKS)}", file=sys.stderr)
        return 2
    if args.claim:
        data, base = {"claims": args.claim, "backend": args.backend}, Path.cwd()
    else:
        try:
            data, base = read_input(args.input)
        except (OSError, ValueError) as exc:
            print(f"cannot read input: {exc}", file=sys.stderr)
            return 2
    result = CHECKS[args.check_id](data, base)
    print(json.dumps(result.to_dict(), sort_keys=True, allow_nan=False))
    return 0


def _locks_lines(reg: Path, project: Path) -> list[str]:
    lines = []
    for claim in registry.load(reg).values():
        src = (project / claim.file).read_text("utf-8")
        current = registry.statement_hash(claim, src)
        mark = "" if current == claim.lock else "   # differs from the lock"
        lines.append(f'{claim.claim_id} = "{current}"{mark}')
    return lines


def locks_main(argv: Sequence[str] | None = None) -> int:
    """Print each claim's current statement hash, marking those that differ from the lock."""
    parser = argparse.ArgumentParser(prog="c5t-lean-locks", description=locks_main.__doc__)
    parser.add_argument("--registry", type=Path, default=registry.DEFAULT_REGISTRY)
    parser.add_argument("--project", type=Path, default=registry.DEFAULT_PROJECT)
    args = parser.parse_args(argv)
    try:
        print("\n".join(_locks_lines(args.registry, args.project)))
    except (OSError, BadInputError) as exc:
        print(f"cannot compute locks: {exc}", file=sys.stderr)
        return 2
    return 0
