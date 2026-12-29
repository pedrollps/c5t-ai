"""Command line for the memory store.

    python -m c5t.memory.lookup --config memory.toml add --items items.json
    python -m c5t.memory.lookup --config memory.toml lookup "Why is there no D term?"
    python -m c5t.memory.lookup --config memory.toml context --scope ratio_control
    python -m c5t.memory.lookup --config memory.toml promote \
        --question "..." --item ADR-0101 --source judge
    python -m c5t.memory.lookup --config memory.toml stale src/ratio.c
    python -m c5t.memory.lookup --config memory.toml verify
    python -m c5t.memory.lookup tune --items items.json \
        --questions qs.json --cutoffs 0.3,0.4,0.5

Every command prints one JSON object. Exit 0 on success, 1 when ``verify`` finds a broken
chain, 2 on bad input or config.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from typing import Any

from .config import ConfigError, MemoryConfig, load_config
from .context import build_context
from .glossary import Glossary, GlossaryError
from .items import ItemError
from .lookup import lookup
from .receipts import verify
from .store import MemoryStore, StoreError
from .tune import SetError, load_items, load_questions, sweep


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="c5t.memory.lookup", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--config", help="memory.toml (needed by every command but tune)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("add", help="add items from a JSON file").add_argument("--items", required=True)
    look = sub.add_parser("lookup", help="layered lookup of one question")
    look.add_argument("question")
    look.add_argument("--k", type=int)
    sub.add_parser("context", help="build the L1 block").add_argument("--scope", required=True)
    promote = sub.add_parser("promote", help="give a verified answer an exact key")
    promote.add_argument("--question", required=True)
    promote.add_argument("--item", required=True)
    promote.add_argument("--source", required=True, choices=["judge", "decision"])
    sub.add_parser("stale", help="mark items of changed files STALE").add_argument(
        "files", nargs="+"
    )
    sub.add_parser("verify", help="check the receipt chain")
    tune = sub.add_parser("tune", help="score a question set over several cut-offs")
    tune.add_argument("--items", required=True)
    tune.add_argument("--questions", required=True)
    tune.add_argument("--glossary")
    tune.add_argument("--cutoffs", default="0.3,0.4,0.5")
    tune.add_argument("--stem", action="store_true", help="coverage_stem on")
    return parser


def _store_command(args: argparse.Namespace, config: MemoryConfig) -> tuple[dict[str, Any], int]:
    if args.command == "verify":
        if not config.receipts:
            raise ConfigError("no [memory] receipts path in the config")
        problems = verify(config.receipts) if config.receipts.exists() else []
        return {"ok": not problems, "problems": problems}, 0 if not problems else 1
    with MemoryStore(config) as store:
        if args.command == "add":
            return {"added": store.add_many(load_items(args.items))}, 0
        if args.command == "lookup":
            return lookup(store, args.question, args.k).to_dict(), 0
        if args.command == "context":
            return dataclasses.asdict(build_context(store, args.scope)), 0
        if args.command == "promote":
            return {"promoted": store.promote(args.question, args.item, args.source)}, 0
        return {"stale": store.mark_stale(args.files)}, 0


def _tune(args: argparse.Namespace, config: MemoryConfig | None) -> dict[str, Any]:
    config = config or MemoryConfig()
    if args.glossary:
        config = dataclasses.replace(config, glossary=Glossary.from_toml(args.glossary))
    if args.stem:
        config = dataclasses.replace(config, coverage_stem=True)
    try:
        cutoffs = [float(c) for c in args.cutoffs.split(",") if c.strip()]
    except ValueError as exc:
        raise SetError(f"bad --cutoffs: {args.cutoffs}") from exc
    runs = sweep(load_items(args.items), load_questions(args.questions), config, cutoffs)
    return {"runs": runs}


def run(argv: Sequence[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config) if args.config else None
        if args.command == "tune":
            return _tune(args, config), 0
        if config is None:
            raise ConfigError(f"{args.command} needs --config")
        return _store_command(args, config)
    except (ConfigError, GlossaryError, ItemError, SetError, StoreError, ValueError) as exc:
        return {"error": str(exc)}, 2


def main(argv: Sequence[str] | None = None) -> int:
    payload, code = run(argv)
    json.dump(payload, sys.stdout, indent=1, ensure_ascii=False)
    sys.stdout.write("\n")
    return code
