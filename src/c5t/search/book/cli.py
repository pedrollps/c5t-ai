"""Command line: c5t-book find, set-pdf and where, all printing JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.search.book import paths, run
from c5t.search.book.wants import WantsError, load


def parser() -> argparse.ArgumentParser:
    """Arguments of every command."""
    top = argparse.ArgumentParser(prog="c5t-book", description=__doc__)
    sub = top.add_subparsers(dest="command", required=True)
    f = sub.add_parser("find", help="locate and crop every equation of book.toml")
    f.add_argument("--config", type=Path, default=Path("book.toml"))
    f.add_argument("--out", type=Path, default=Path("book"))
    f.add_argument("--no-ask", action="store_true", help="never ask for a PDF path")
    s = sub.add_parser("set-pdf", help="save the PDF path of a source")
    s.add_argument("source")
    s.add_argument("pdf", type=Path)
    w = sub.add_parser("where", help="show the saved PDF paths")
    w.add_argument("source", nargs="?")
    return top


def main(argv: list[str] | None = None) -> int:
    """0 every equation found once; 1 some ambiguous or missing; 2 bad input; 3 no pypdfium2."""
    args = parser().parse_args(argv)
    try:
        out, code = _run(args)
    except (WantsError, paths.PathsError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return code


def _run(args) -> tuple[dict, int]:
    if args.command == "set-pdf":
        return {"source": args.source, **paths.remember(args.source, args.pdf)}, 0
    if args.command == "where":
        known = paths.load()
        return ({args.source: known.get(args.source)} if args.source else known), 0
    return _find(args)


def _find(args) -> tuple[dict, int]:
    ask = None if args.no_ask or not sys.stdin.isatty() else input
    report = run.build(load(args.config), args.out, ask)
    if any("pypdfium2" in m["reason"] for m in report["not_found"]):
        return report, 3
    clean = not report["not_found"] and all(i["status"] == "found" for i in report["items"])
    return report, 0 if clean else 1
