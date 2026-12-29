"""Command line: c5t-index build, find, stale and map, all printing JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c5t.search.index import build, lookup, stale
from c5t.search.index.config import ConfigError, load
from c5t.search.index.store import MAP_NAME

LAYERS = (build.PROJECT, "pc")


def parser() -> argparse.ArgumentParser:
    """Arguments of every command."""
    top = argparse.ArgumentParser(prog="c5t-index", description=__doc__)
    top.add_argument("--config", type=Path, default=Path("index.toml"))
    sub = top.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="index the project and the PC roots")
    b.add_argument("--layer", choices=(*LAYERS, "all"), default="all")
    f = sub.add_parser("find", help="look a question up, project first, then the PC")
    f.add_argument("question")
    f.add_argument("--no-log", action="store_true")
    s = sub.add_parser("stale", help="files that changed, vanished or appeared since the build")
    s.add_argument("--layer", choices=LAYERS, default="pc")
    m = sub.add_parser("map", help="print the readable top map of a layer")
    m.add_argument("--layer", choices=LAYERS, default="pc")
    return top


def main(argv: list[str] | None = None) -> int:
    """Run a command; exit 0, 1 when find finds nothing or stale finds changes, 2 on errors."""
    args = parser().parse_args(argv)
    try:
        cfg = load(args.config)
    except ConfigError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    if args.command == "map":
        path = cfg.index_dir / args.layer / f"{MAP_NAME}.md"
        if not path.exists():
            print(json.dumps({"error": f"{path} not built"}), file=sys.stderr)
            return 2
        print(path.read_text("utf-8"), end="")
        return 0
    out, code = _run(cfg, args)
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return code


def _run(cfg, args) -> tuple[dict, int]:
    if args.command == "build":
        layers = LAYERS if args.layer == "all" else (args.layer,)
        done = {layer: build.build(cfg, layer) for layer in layers}
        return {
            k: {"folders": len(v["folders"]), "files": sum(r["files"] for r in v["folders"])}
            for k, v in done.items()
        }, 0
    if args.command == "find":
        result = lookup.find(cfg, args.question, log=not args.no_log)
        return result, 0 if result["found"] else 1
    try:
        report = stale.check(cfg, args.layer)
    except FileNotFoundError:
        return {"error": f"layer {args.layer} not built"}, 2
    return report, 0 if report["clean"] else 1
