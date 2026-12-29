"""Shared command line for pack checks: ``<prog> <check_id> --input <file.json | ->``.

Prints the CheckResult as one JSON object on stdout and exits 0 whatever the
status. A usage problem (unknown check, unreadable or invalid JSON) exits 2.
Paths in the input are relative to the input file's folder (stdin: the current
folder).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from c5t.core.check_input import read_input

Runner = Callable[[str, dict, Path], Any]


def main(
    prog: str,
    doc: str | None,
    check_ids: Iterable[str],
    run: Runner,
    argv: Sequence[str] | None = None,
) -> int:
    known = sorted(check_ids)
    parser = argparse.ArgumentParser(prog=prog, description=doc)
    parser.add_argument("check_id", help=f"one of: {', '.join(known)}")
    parser.add_argument("--input", required=True, help="JSON file, or - for stdin")
    args = parser.parse_args(argv)
    if args.check_id not in known:
        print(f"unknown check {args.check_id!r}; known: {known}", file=sys.stderr)
        return 2
    try:
        data, base = read_input(args.input)
    except (OSError, ValueError) as exc:
        print(f"cannot read input: {exc}", file=sys.stderr)
        return 2
    result = run(args.check_id, data, base)
    print(json.dumps(result.to_dict(), sort_keys=True, allow_nan=False))
    return 0
