"""c5t-graph: command line for the objects graph, the exploration graph and the Obsidian export.

    c5t-graph --config memory.toml objects [--live-only] [--around ID --depth N]
    c5t-graph --config memory.toml exploration [--handoffs DIR]
    c5t-graph --config memory.toml obsidian --out FOLDER

Every command prints one JSON object. Exit 0 = fine, 2 = bad input or a folder it won't touch.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .attempts import Attempts
from .config import ConfigError, load_config
from .exploration import exploration_graph
from .graph import Graph, objects_graph
from .obsidian import ExportError, export
from .planner import plan, wake
from .store import MemoryStore, StoreError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="c5t-graph", description=__doc__.splitlines()[0])
    p.add_argument("--config", required=True, help="memory.toml")
    sub = p.add_subparsers(dest="command", required=True)
    obj = sub.add_parser("objects")
    obj.add_argument("--live-only", action="store_true")
    obj.add_argument("--around")
    obj.add_argument("--depth", type=int, default=1)
    sub.add_parser("exploration").add_argument("--handoffs", type=Path)
    sub.add_parser("obsidian").add_argument("--out", type=Path, required=True)
    pl = sub.add_parser("plan", help="where work is missing; with --state only when memory changed")
    pl.add_argument("--state", type=Path, help="planner state file (wake only on change)")
    return p


def _graph(graph: Graph) -> dict[str, Any]:
    return dataclasses.asdict(graph)


def _command(args: argparse.Namespace, store: MemoryStore) -> dict[str, Any]:
    if args.command == "objects":
        graph = objects_graph(store, include_dead=not args.live_only)
        if args.around:
            if graph.node(args.around) is None:
                raise ValueError(f"no item {args.around}")
            graph = graph.neighbors(args.around, args.depth)
        return _graph(graph)
    if args.command == "plan":
        if args.state is None:
            return plan(store).to_dict()
        woke = wake(store, args.state)
        return woke.to_dict() if woke else {"changed": False, "steps": []}
    attempts = Attempts(store)
    if args.command == "exploration":
        return _graph(exploration_graph(store, attempts, args.handoffs))
    return dataclasses.asdict(export(store, attempts, args.out))


def run(argv: Sequence[str] | None = None) -> tuple[dict[str, Any], int]:
    args = _parser().parse_args(argv)
    try:
        with MemoryStore(load_config(args.config)) as store:
            return _command(args, store), 0
    except (ConfigError, StoreError, ExportError, OSError, ValueError) as exc:
        return {"error": str(exc)}, 2


def main(argv: Sequence[str] | None = None) -> int:
    payload, code = run(argv)
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return code
