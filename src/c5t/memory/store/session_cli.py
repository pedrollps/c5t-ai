"""c5t-session: command line for tries, the brake, handoffs, the context assembler and imports.

    c5t-session --config memory.toml check --intent I --diff-file change.diff
    c5t-session --config memory.toml record --intent I --diff-file F --outcome fail --error-file E
    c5t-session --config memory.toml history --intent I
    c5t-session --config memory.toml reset --intent I --by owner --reason "new approach"
    c5t-session handoffs --dir .c5t/handoffs [--intent I]
    c5t-session --config memory.toml assemble --scope S --intent I [--symbol FILE:NAME ...]
    c5t-session --config memory.toml import old-sessions.jsonl [--scope S]
    c5t-session --config memory.toml stale-git [--root DIR]
    c5t-session --config memory.toml recheck [--root DIR]
    c5t-session --config memory.toml overview   (what the ops screen reads)

Every command prints one JSON object. Exit 0 = fine, 1 = blocked or brake on, 2 = bad input.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import handoff, overview
from .assembler import Request, assemble
from .attempts import Attempts
from .config import ConfigError, load_config
from .fingerprint import diff_sha256, error_fp
from .git_stale import mark_from_git
from .importer import import_history
from .items import ItemError
from .recheck import recheck_stale
from .store import MemoryStore, StoreError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-session", description=__doc__.splitlines()[0])
    p.add_argument("--config", help="memory.toml (every command but handoffs)")
    p.add_argument("--handoffs", type=Path, help="folder for handoff envelopes")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("check", "record"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--intent", required=True)
        cmd.add_argument("--diff-file", type=Path, required=True)
    rec = sub.choices["record"]
    rec.add_argument("--outcome", choices=("pass", "fail"), required=True)
    rec.add_argument("--error-file", type=Path)
    rec.add_argument("--receipt")
    rec.add_argument("--agent", default="worker")
    sub.add_parser("history").add_argument("--intent", required=True)
    reset = sub.add_parser("reset")
    reset.add_argument("--intent", required=True)
    reset.add_argument("--by", required=True)
    reset.add_argument("--reason", required=True)
    hand = sub.add_parser("handoffs")
    hand.add_argument("--dir", type=Path, required=True)
    hand.add_argument("--intent")
    asm = sub.add_parser("assemble")
    asm.add_argument("--scope", required=True)
    asm.add_argument("--intent", required=True)
    asm.add_argument("--symbol", action="append", default=[], help="FILE:NAME, repeatable")
    asm.add_argument("--root", type=Path, default=Path.cwd())
    asm.add_argument("--max-bytes", type=int, default=10 * 1024)
    imp = sub.add_parser("import")
    imp.add_argument("file", type=Path)
    imp.add_argument("--scope", default="")
    sub.add_parser("overview")
    for name in ("stale-git", "recheck"):
        sub.add_parser(name).add_argument("--root", type=Path, default=Path.cwd())
    return p


def _symbols(raw: list[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    grouped: dict[str, list[str]] = {}
    for spec in raw:
        file, sep, name = spec.rpartition(":")
        if not sep or not file or not name:
            raise ValueError(f"--symbol needs FILE:NAME, got {spec!r}")
        grouped.setdefault(file, []).append(name)
    return tuple((f, tuple(n)) for f, n in grouped.items())


def _record(args: argparse.Namespace, attempts: Attempts) -> tuple[dict[str, Any], int]:
    diff = diff_sha256(args.diff_file.read_text("utf-8"))
    efp = error_fp(args.error_file.read_text("utf-8")) if args.error_file else None
    seq = attempts.record(args.intent, diff, args.outcome, efp, args.receipt, args.agent)
    out: dict[str, Any] = {"seq": seq, "brake_on": attempts.brake_on(args.intent)}
    if out["brake_on"] and args.handoffs:
        env = handoff.breaker_trip(args.intent, args.agent, attempts.history(args.intent))
        stored, new = handoff.write(args.handoffs, env)
        out["breaker_trip"] = {"id": stored.id, "new": new}
    return out, 1 if out["brake_on"] else 0


def _with_store(args: argparse.Namespace, store: MemoryStore) -> tuple[dict[str, Any], int]:
    attempts = Attempts(store)
    cmd = args.command
    if cmd == "check":
        verdict = attempts.check(args.intent, diff_sha256(args.diff_file.read_text("utf-8")))
        return dataclasses.asdict(verdict), 0 if verdict.allowed else 1
    if cmd == "record":
        return _record(args, attempts)
    if cmd == "history":
        return {
            "intent": args.intent,
            "tries": attempts.history(args.intent),
            "brake_on": attempts.brake_on(args.intent),
        }, 0
    if cmd == "reset":
        attempts.reset(args.intent, args.by, args.reason)
        return {"intent": args.intent, "brake_on": attempts.brake_on(args.intent)}, 0
    if cmd == "assemble":
        req = Request(
            args.scope, args.intent, args.handoffs, _symbols(args.symbol), args.root, args.max_bytes
        )
        return dataclasses.asdict(assemble(store, attempts, req)), 0
    return _store_only(args, store, attempts)


def _store_only(
    args: argparse.Namespace, store: MemoryStore, attempts: Attempts
) -> tuple[dict[str, Any], int]:
    """Commands that read or fix the store as a whole: import, overview, stale-git, recheck."""
    cmd = args.command
    if cmd == "import":
        return dataclasses.asdict(import_history(store, args.file, args.scope)), 0
    if cmd == "overview":
        return overview.build(store, attempts), 0
    if cmd == "stale-git":
        return dataclasses.asdict(mark_from_git(store, args.root)), 0
    return {"rechecked": [dataclasses.asdict(r) for r in recheck_stale(store, args.root)]}, 0


def run(argv: Sequence[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        if args.command == "handoffs":
            envs = handoff.open_envelopes(args.dir, args.intent)
            return {"open": [e.to_dict() for e in envs]}, 0
        if not args.config:
            raise ConfigError(f"{args.command} needs --config")
        with MemoryStore(load_config(args.config)) as store:
            return _with_store(args, store)
    except (ConfigError, ItemError, StoreError, handoff.HandoffError, OSError, ValueError) as exc:
        return {"error": str(exc)}, 2


def main(argv: Sequence[str] | None = None) -> int:
    payload, code = run(argv)
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
