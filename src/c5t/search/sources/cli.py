"""Command line.

  c5t-search check <check_id> --input <json file or ->   result JSON on stdout
  c5t-search find "<query>" [--source NAME ...] [--limit N]
                  [--sources-toml PATH] [--out candidates.toml]
  c5t-search zotero [--db zotero.sqlite] [--query WORDS] [--doi DOI] [--hash]
                  read-only: items of the Zotero library and their PDFs (doc_sha256 with --hash)
  c5t-search web "<query>" [--searxng URL] [--limit N] [--read N]
                  open web through a local SearXNG; --read N reads the top N pages (trafilatura)

`check` is the shape the judge's pack bridge calls. `find` is the same check with flags,
for a person at the terminal. Exit code: 0 when the check ran (any status), 2 on bad
usage. The status, not the exit code, carries the result.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import web, zotero
from .adapters import ADAPTERS, DEFAULT_SOURCES
from .check import CHECK_IDS, run


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="c5t-search",
        description="c5t search pack: find candidate sources. Candidates only, never a verdict.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="run a pack check from JSON input")
    check.add_argument("check_id", choices=CHECK_IDS)
    check.add_argument("--input", required=True, help="JSON file, or - for stdin")
    find = sub.add_parser("find", help="search and write candidates.toml")
    find.add_argument("query")
    find.add_argument(
        "--source",
        action="append",
        choices=sorted(ADAPTERS),
        help=f"repeatable; default: {', '.join(DEFAULT_SOURCES)}",
    )
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--sources-toml")
    find.add_argument("--out", default="candidates.toml")
    z = sub.add_parser("zotero", help="read-only list of the Zotero library")
    z.add_argument("--db", type=Path, default=zotero.default_db())
    z.add_argument("--query", default="")
    z.add_argument("--doi", default="")
    z.add_argument("--hash", action="store_true", help="add doc_sha256 of each PDF")
    w = sub.add_parser("web", help="open-web search through a local SearXNG (below papers)")
    w.add_argument("query")
    w.add_argument("--searxng", default="", help=f"default: $C5T_SEARXNG_URL or {web.DEFAULT_URL}")
    w.add_argument("--limit", type=int, default=10)
    w.add_argument("--read", type=int, default=0, help="read the top N pages as text")
    return parser


def _web(args: argparse.Namespace) -> int:
    try:
        out = web.run(args.query, args.searxng, args.limit, args.read)
    except web.WebError as exc:
        print(f"c5t-search: {exc}", file=sys.stderr)
        return 2
    json.dump(out, sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


def _zotero(args: argparse.Namespace) -> int:
    try:
        items = zotero.find(zotero.read_library(args.db), args.query, args.doi)
    except (OSError, ValueError) as exc:
        print(f"c5t-search: {exc}", file=sys.stderr)
        return 2
    out = []
    for it in items:
        pdfs = [{"path": str(p), "exists": p.is_file()} for p in it.pdfs]
        for pdf in pdfs if args.hash else []:
            if pdf["exists"]:
                pdf["doc_sha256"] = zotero.doc_sha256(Path(pdf["path"]))
        out.append({"key": it.key, "title": it.title, "doi": it.doi, "year": it.year,
                    "authors": it.authors, "pdfs": pdfs})  # fmt: skip
    json.dump({"items": out}, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


def _read_input(where: str) -> dict[str, Any]:
    text = sys.stdin.read() if where == "-" else Path(where).read_text("utf-8")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("input JSON must be an object")
    return data


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "zotero":
        return _zotero(args)
    if args.command == "web":
        return _web(args)
    if args.command == "check":
        try:
            data = _read_input(args.input)
        except (OSError, ValueError) as exc:
            print(f"c5t-search: cannot read input: {exc}", file=sys.stderr)
            return 2
        result = run(args.check_id, data)
    else:
        data = {
            "query": args.query,
            "sources": args.source or list(DEFAULT_SOURCES),
            "limit": args.limit,
            "sources_toml": args.sources_toml,
            "out": args.out,
        }
        result = run("search.find", data)
    json.dump(result.to_dict(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
