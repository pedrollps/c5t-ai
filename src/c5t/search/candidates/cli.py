"""Command-line surface: validate/dedupe a candidate file, or discover via an adapter."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from .adapters import ADAPTERS, AdapterError
from .adapters.base import Opener
from .brief import render_brief
from .candidates import (
    Candidate,
    CandidateError,
    dedupe,
    parse_candidates,
    to_json,
    to_toml,
)
from .known import drop_known
from .manual import manual_candidates
from .perplexity import DiscoveryError, Transport, discover, urllib_transport
from .request import list_requests, new_request


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="c5t-candidates")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "dedupe"):
        command = sub.add_parser(name)
        command.add_argument("--from", dest="source", required=True)
        command.add_argument("--json", action="store_true", dest="as_json")
    find = sub.add_parser("discover")
    find.add_argument("--adapter", choices=["perplexity", *ADAPTERS], required=True)
    find.add_argument("--query", required=True)
    find.add_argument("--max", type=int, default=10, dest="max_results")
    find.add_argument("--domains", default="", help="comma-separated host filter")
    find.add_argument("--out", required=True)
    find.add_argument("--known", default=None, help="sources.toml; drop what it already has")
    manual = sub.add_parser("import", help="import only what a human already saw")
    manual.add_argument("--from", dest="source", required=True)
    manual.add_argument("--query", default="")
    manual.add_argument("--out", required=True)
    brief = sub.add_parser("brief", help="render a research request for the human")
    brief.add_argument("--topic", required=True)
    brief.add_argument("--why", default="")
    brief.add_argument("--must", action="append", default=[])
    brief.add_argument("--avoid", action="append", default=[])
    brief.add_argument("--format", choices=["perplexity", "generic"], default="perplexity")
    brief.add_argument("--out", default=None)
    request = sub.add_parser("request", help="create or list research requests")
    request.add_argument("--root", type=Path, default=Path("."))
    request.add_argument("--list", action="store_true", dest="as_list")
    request.add_argument("--topic", default="")
    request.add_argument("--why", default="")
    request.add_argument("--must", action="append", default=[])
    request.add_argument("--avoid", action="append", default=[])
    return parser


def _write(found: list[Candidate], out: Path) -> None:
    tmp = out.with_name(f".{out.name}.tmp.toml")  # .toml so parse_candidates re-validates it
    try:
        tmp.write_text(to_toml(found), encoding="utf-8")
        parse_candidates(tmp)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)


def _find(
    args: argparse.Namespace, transport: Transport, cache_dir: Path | None, opener: Opener | None
) -> list[Candidate]:
    domains = [d.strip() for d in args.domains.split(",") if d.strip()]
    if args.adapter == "perplexity":
        return discover(
            args.query,
            max_results=args.max_results,
            domains=domains,
            transport=transport,
            cache_dir=cache_dir,
        )
    if domains:
        raise AdapterError("--domains only applies to the perplexity adapter")
    return ADAPTERS[args.adapter](args.query, max_results=args.max_results, opener=opener)


def _discover(
    args: argparse.Namespace, transport: Transport, cache_dir: Path | None, opener: Opener | None
) -> int:
    out = Path(args.out)
    try:
        found = _find(args, transport, cache_dir, opener)
        if args.known:
            found = drop_known(found, args.known)
        if not found:
            raise CandidateError("no new candidates; nothing written")
        _write(found, out)
    except (DiscoveryError, AdapterError, CandidateError, OSError) as exc:
        print(f"c5t-candidates: {exc}", file=sys.stderr)
        return 2
    print(f"c5t-candidates: wrote {len(found)} candidate(s) to {out}")
    return 0


def _import(args: argparse.Namespace) -> int:
    source = Path(args.source)
    out = Path(args.out)
    try:
        text = source.read_text(encoding="utf-8")
        found = manual_candidates(text, query=args.query)
        _write(found, out)
    except (OSError, UnicodeDecodeError, CandidateError) as exc:
        print(f"c5t-candidates: {exc}", file=sys.stderr)
        return 2
    print(f"c5t-candidates: imported {len(found)} candidate(s) to {out}")
    return 0


def _brief(args: argparse.Namespace) -> int:
    try:
        text = render_brief(
            args.topic,
            why=args.why,
            must=args.must,
            avoid=args.avoid,
            format=args.format,
        )
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"c5t-candidates: wrote research brief to {out}")
        else:
            sys.stdout.write(text)
    except (OSError, ValueError) as exc:
        print(f"c5t-candidates: {exc}", file=sys.stderr)
        return 2
    return 0


def _request(args: argparse.Namespace) -> int:
    try:
        if args.as_list:
            for path in list_requests(args.root):
                print(path)
            return 0
        if not args.topic:
            raise ValueError("--topic is required unless --list")
        path = new_request(
            args.root,
            args.topic,
            why=args.why,
            must=args.must,
            avoid=args.avoid,
        )
        print(f"c5t-candidates: wrote research request to {path}")
    except (OSError, ValueError) as exc:
        print(f"c5t-candidates: {exc}", file=sys.stderr)
        return 2
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Transport = urllib_transport,
    cache_dir: Path | None = None,
    opener: Opener | None = None,
) -> int:
    args = _parser().parse_args(argv)
    if args.command == "discover":
        return _discover(args, transport, cache_dir, opener)
    if args.command == "import":
        return _import(args)
    if args.command == "brief":
        return _brief(args)
    if args.command == "request":
        return _request(args)
    try:
        candidates = dedupe(parse_candidates(args.source))
    except CandidateError as exc:
        print(f"c5t-candidates: {exc}", file=sys.stderr)
        return 2
    if args.command == "dedupe" and args.as_json:
        sys.stdout.write(to_json(candidates))
    else:
        print(f"c5t-candidates: {len(candidates)} candidate(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
